"""The guided tour: reachable from every page's top navigation, shown
once after the first completed setup with a skip button, never again
after "done" (Settings then goes straight home), and every editor tab
links to its own section. Over real HTTP against the sandboxed server.
"""

import http.client
import os
import shutil
import threading
import unittest
import urllib.parse
from http.server import ThreadingHTTPServer

import support
import config_store
import server
import webui


class F:
    httpd = None
    port = None
    sandbox = None
    project = None
    old_config = None
    old_appdata = None
    fake_exe = None
    projects_dir = None


def setUpModule():
    F.sandbox = support.make_sandbox()
    F.projects_dir = F.sandbox / "projects"
    F.projects_dir.mkdir()
    F.project = support.copy_test_project(F.projects_dir)
    F.fake_exe = support.make_fake_orca(F.sandbox)
    F.old_config = config_store.CONFIG_PATH
    config_store.CONFIG_PATH = F.sandbox / "config.json"
    F.old_appdata = os.environ.get("APPDATA")
    os.environ["APPDATA"] = str(F.sandbox / "AppData")
    server.state["session"] = None
    F.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    F.port = F.httpd.server_address[1]
    threading.Thread(target=F.httpd.serve_forever, daemon=True).start()


def tearDownModule():
    F.httpd.shutdown()
    F.httpd.server_close()
    server.state["session"] = None
    config_store.CONFIG_PATH = F.old_config
    if F.old_appdata is None:
        os.environ.pop("APPDATA", None)
    else:
        os.environ["APPDATA"] = F.old_appdata
    shutil.rmtree(F.sandbox, ignore_errors=True)


def request(method, url, form=None):
    conn = http.client.HTTPConnection("127.0.0.1", F.port, timeout=10)
    try:
        if form is None:
            conn.request(method, url)
        else:
            conn.request(method, url, body=urllib.parse.urlencode(form),
                         headers={"Content-Type":
                                  "application/x-www-form-urlencoded"})
        r = conn.getresponse()
        return r.status, dict(r.getheaders()), r.read().decode("utf-8")
    finally:
        conn.close()


def configured(**extra):
    config = {"slicer_exe": str(F.fake_exe),
              "projects_dir": str(F.projects_dir),
              "printers": ["Bambu Lab H2C 0.4 nozzle"]}
    config.update(extra)
    config_store.save(config)
    return config


class TestTourOverHttp(unittest.TestCase):
    def setUp(self):
        server.state["session"] = None

    # ---------------------------------------------------------- tour
    def test_tour_is_in_the_navigation_of_every_page(self):
        configured()
        for url in ("/", "/setup", "/files", "/diagnostics", "/limits",
                    "/tour"):
            _s, _h, body = request("GET", url)
            self.assertIn('href="/tour">Help and tour</a>', body, url)

    def test_tour_page_names_every_tab_and_the_navigation_rules(self):
        configured()
        status, _h, body = request("GET", "/tour")
        self.assertEqual(status, 200)
        for tab_id, name in webui.EDITOR_TABS:
            self.assertIn(f'id="tab-{tab_id}"', body)
            self.assertIn(f"Open the {name} tab", body)
        self.assertIn('id="tab-review"', body)
        self.assertIn("Landmarks", body)
        self.assertIn("OrcaSlicer", body)
        self.assertNotIn("Skip the tour", body)

    def test_first_setup_leads_into_the_tour_and_only_once(self):
        config_store.save({})
        status, headers, _b = request("POST", "/setup", {
            "slicer_exe": str(F.fake_exe),
            "projects_dir": str(F.projects_dir)})
        self.assertEqual(status, 303)
        # No printer chosen yet: that comes first.
        self.assertTrue(headers["Location"].startswith("/printers"))
        config_store.add_names(config_store.load(), "printers",
                               ["Bambu Lab H2C 0.4 nozzle"])
        status, headers, _b = request("POST", "/setup", {
            "slicer_exe": str(F.fake_exe),
            "projects_dir": str(F.projects_dir)})
        self.assertTrue(headers["Location"].startswith("/tour?first=1"))
        _s, _h, body = request("GET", "/tour?first=1")
        self.assertIn("Skip the tour", body)
        self.assertIn("Start using Orca-Accessible-Wrapper", body)

        status, headers, _b = request("POST", "/tour/done", {})
        self.assertEqual(status, 303)
        self.assertTrue(headers["Location"].startswith("/"))
        self.assertTrue(config_store.load().get("tour_seen"))

        status, headers, _b = request("POST", "/setup", {
            "slicer_exe": str(F.fake_exe),
            "projects_dir": str(F.projects_dir)})
        self.assertTrue(headers["Location"].startswith("/?msg="))

    def test_every_editor_tab_links_to_its_tour_section(self):
        configured()
        status, _h, _b = request("POST", "/open", {"path": str(F.project)})
        self.assertEqual(status, 303)
        for tab_id, name in webui.EDITOR_TABS:
            _s, _h, body = request("GET", f"/project/{tab_id}")
            self.assertIn(f'href="/tour#tab-{tab_id}">What the {name} tab '
                          f"is for</a>", body, tab_id)
        request("POST", "/project/close", {})


if __name__ == "__main__":
    unittest.main()
