"""Server mode: which addresses the server answers to when browsers on
other machines may use it, which posts it still refuses, and the
command line options. Everything stays on 127.0.0.1; another machine's
browser is played by the Host header it would send."""

import contextlib
import http.client
import io
import socket
import sys
import threading
import unittest
from unittest import mock

import support  # noqa: F401  (sandboxes APPDATA before app imports)
import orca_accessible_wrapper
import appwindow
import config_store
import filedialog
import server
import servermode
import webui

NAMES = {"printbox", "printbox.local"}


class ServerModeCase(unittest.TestCase):
    names = NAMES

    def setUp(self):
        self._old_config = config_store.CONFIG_PATH
        config_store.CONFIG_PATH = support.make_sandbox() / "config.json"
        server.state["session"] = None
        self.httpd = server.make_server(0, names=self.names)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever,
                         daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        config_store.CONFIG_PATH = self._old_config

    def ask(self, method, path, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body="" if method == "POST" else None,
                         headers={k.replace("_", "-"): v
                                  for k, v in headers.items()})
            r = conn.getresponse()
            return r.status, r.read().decode("utf-8")
        finally:
            conn.close()


class TestWhoIsAsking(ServerModeCase):
    def test_ip_addresses_and_the_machines_names_are_accepted(self):
        for host in (f"192.0.2.15:{self.port}", "192.0.2.15:9000",
                     "198.51.100.7", "[fe80::1]:8462", "localhost:9000",
                     f"PrintBox:{self.port}", "printbox.local"):
            with self.subTest(host=host):
                self.assertEqual(self.ask("GET", "/setup", Host=host)[0], 200)

    def test_other_names_are_refused_with_the_way_out(self):
        for host in ("evil.example", "printbox.evil.example",
                     "192.0.2.15.evil.example", "localhost.evil.example",
                     "[broken", ""):
            with self.subTest(host=host):
                status, body = self.ask("GET", "/setup", Host=host)
                self.assertEqual(status, 403)
                self.assertIn("--allow-host", body)

    def test_a_post_from_the_page_itself_is_accepted(self):
        for host in ("192.0.2.15:8462", "printbox:8462", "PrintBox"):
            with self.subTest(host=host):
                status, _b = self.ask("POST", "/project/close", Host=host,
                                      Origin=f"http://{host}".lower())
                self.assertEqual(status, 303)

    def test_a_post_from_anywhere_else_is_refused(self):
        host = "192.0.2.15:8462"
        for origin in ("http://evil.example", "http://192.0.2.15:9999",
                       "http://192.0.2.15", "http://printbox:8462",
                       "https://192.0.2.15:8462", "null"):
            with self.subTest(origin=origin):
                status, _b = self.ask("POST", "/project/close", Host=host,
                                      Origin=origin)
                self.assertEqual(status, 403)
        status, _b = self.ask("POST", "/project/close", Host=host,
                              Referer="http://192.0.2.15:8462.evil.example/")
        self.assertEqual(status, 403)


class TestWindowModeIsUnchanged(ServerModeCase):
    names = None

    def test_a_network_address_is_still_refused(self):
        for host in (f"192.0.2.15:{self.port}", "localhost:9000"):
            self.assertEqual(self.ask("GET", "/setup", Host=host)[0], 403)

    def test_only_this_machine_is_listened_on(self):
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")


class TestBrowseIsOff(ServerModeCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(filedialog, "enabled", False)
        patch.start()
        self.addCleanup(patch.stop)

    def test_pages_offer_no_browse_button(self):
        self.assertEqual(webui.browse_button("path", "any", "it"), "")
        self.assertNotIn("data-browse-for", self.ask("GET", "/setup")[1])

    def test_no_dialog_opens_on_the_server(self):
        with mock.patch.object(filedialog, "choose") as choose:
            _s, body = self.ask("POST", "/browse")
        choose.assert_not_called()
        self.assertIn("type the full path", body)


class TestCommandLine(unittest.TestCase):
    def test_both_entry_points_start_the_server(self):
        argv = ["--server", "--host", "0.0.0.0", "--port", "9000",
                "--allow-host", "a.example", "--allow-host", "b.example"]
        for main in (orca_accessible_wrapper.main, appwindow.main):
            with mock.patch.object(servermode, "run", return_value=0) as run:
                self.assertEqual(main(argv), 0)
            run.assert_called_once_with("0.0.0.0", 9000,
                                        ["a.example", "b.example"])

    def test_the_installed_server_program_needs_no_option(self):
        folder = "C:\\Program Files\\Orca-Accessible-Wrapper\\"
        with mock.patch.object(sys, "executable", folder
                               + "Orca-Accessible-Wrapper-Server.exe"), \
                mock.patch.object(servermode, "run",
                                  return_value=0) as run:
            self.assertEqual(appwindow.main(["--port", "9000"]), 0)
        run.assert_called_once_with(None, 9000, None)
        self.assertFalse(appwindow.is_server_program(
            folder + "Orca-Accessible-Wrapper.exe"))

    def test_wrong_options_are_refused(self):
        for argv in (["--host", "0.0.0.0"], ["--port", "9000"],
                     ["--server", "--port", "0"]):
            with self.subTest(argv=argv), \
                    contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                servermode.parse(argv)

    def test_this_machine_only_unless_told_otherwise(self):
        with mock.patch.object(server, "make_server",
                               side_effect=OSError("stop")) as make, \
                contextlib.redirect_stdout(io.StringIO()):
            servermode.run()
        self.assertEqual(make.call_args.kwargs["host"], "127.0.0.1")

    def test_a_port_in_use_is_a_message_not_a_crash(self):
        out = io.StringIO()
        with socket.socket() as busy, contextlib.redirect_stdout(out):
            busy.bind(("127.0.0.1", 0))
            busy.listen(1)
            self.assertEqual(servermode.run(port=busy.getsockname()[1]), 1)
        self.assertIn("--port", out.getvalue())


if __name__ == "__main__":
    unittest.main()
