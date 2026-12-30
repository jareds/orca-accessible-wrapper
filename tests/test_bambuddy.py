"""The connection to Bambuddy: its settings page and the test button.

Bambuddy is played by tests/fake_bambuddy.py; no real one is contacted.
"""

import os
import socket
import stat
import unittest
from unittest import mock

import support  # noqa: F401  (sys.path setup)
import bambuddy
import config_store
import diagnostics
from fake_bambuddy import ACCESS_CODE, KEY, FakeBambuddy
from test_printers import Case


class AddressTests(unittest.TestCase):

    def test_what_people_type_and_paste(self):
        for typed, kept in (
                ("http://bambuddy.local:8000", "http://bambuddy.local:8000"),
                ("  bambuddy.local:8000 ", "http://bambuddy.local:8000"),
                ("bambuddy", "http://bambuddy"),
                ("https://Prints.Example/queue?tab=1#top",
                 "https://prints.example"),
                ("http://127.0.0.1:8000/", "http://127.0.0.1:8000"),
                ("http://[::1]:8000/", "http://[::1]:8000")):
            self.assertEqual(bambuddy.clean_address(typed), kept, typed)

    def test_what_is_no_address(self):
        for typed in ("", "  ", "http://", "ftp://bambuddy", "my server",
                      "bambuddy:port", "bambuddy:99999", "bambuddy:0",
                      "http://me:secret@bambuddy", "file:///etc/passwd",
                      "http://a\r\nb"):
            with self.assertRaises(bambuddy.AddressProblem, msg=typed):
                bambuddy.clean_address(typed)


class ConnectionCase(Case):

    def setUp(self):
        super().setUp()
        self.configured()
        self.fake = FakeBambuddy()
        self.addCleanup(self.fake.close)

    def post(self, action="test", address=None, key=KEY):
        return self.request("POST", "/bambuddy", action=action, key=key,
                            address=address or self.fake.address)

    def saved(self):
        return bambuddy.settings(config_store.load())


class SettingsTests(ConnectionCase):

    def test_settings_leads_to_the_page(self):
        _w, body = self.get("/setup")
        self.assertIn('href="/bambuddy"', body)

    def test_every_field_is_labelled_and_described(self):
        _w, body = self.get("/bambuddy")
        for field in ("bambuddy-address", "bambuddy-key"):
            self.assertIn(f'<label for="{field}">', body)
        for note in ("address-problem", "address-note", "key-problem",
                     "key-note"):
            self.assertIn(f'id="{note}"', body)
        for name in bambuddy.PERMISSIONS:
            self.assertIn(name, body)
        self.assertNotIn("Remove the address", body)

    def test_save_contacts_nobody(self):
        where, _b = self.post("save")
        self.assertTrue(where.startswith("/bambuddy?msg=Saved."), where)
        self.assertEqual(self.saved(), (self.fake.address, KEY))
        self.assertEqual(self.fake.requests, [])

    def test_the_key_is_never_shown_or_logged(self):
        where, body = self.post()
        shown = [where, body, self.get("/bambuddy")[1], self.get("/setup")[1],
                 self.post(address="not an address")[1]]
        self.fake.instead["/api/v1/printers/"] = (500, {}, b"")
        shown += self.post()
        shown.append(self.get("/diagnostics")[1])
        for text in filter(None, shown):
            self.assertNotIn(KEY, text)
        self.assertNotIn(KEY, diagnostics.read_recent())
        self.assertNotIn(self.fake.address, diagnostics.read_recent())

    def test_an_empty_key_field_keeps_the_saved_key(self):
        self.post("save")
        self.assertIn("An API key is saved", self.get("/bambuddy")[1])
        self.post("save", key="")
        self.assertEqual(self.saved(), (self.fake.address, KEY))

    def test_the_saved_key_does_not_go_to_a_new_address(self):
        self.post("save")
        other = FakeBambuddy()
        self.addCleanup(other.close)
        where, body = self.post(address=other.address, key="")
        self.assertIsNone(where)
        self.assertIn("Paste the key again", body)
        self.assertIn(other.address, body)
        self.assertEqual(other.requests, [])
        self.assertEqual(self.saved(), (self.fake.address, KEY))

    def test_a_problem_is_at_its_field_and_saves_nothing(self):
        where, body = self.post("save", address="my server")
        self.assertIsNone(where)
        self.assertIn("Nothing was saved.", body)
        self.assertIn('value="my server"', body)
        self.assertRegex(body, r'aria-describedby="address-problem '
                               r'address-note" aria-invalid="true" autofocus')
        self.assertEqual(body.count("autofocus"), 1)
        where, body = self.post("save", key="two words")
        self.assertRegex(body, r'aria-describedby="key-problem key-note" '
                               r'aria-invalid="true" autofocus')
        self.assertEqual(self.saved(), ("", ""))
        _w, body = self.post("save", address="my server", key="two words")
        self.assertEqual(body.count("autofocus"), 1)

    def test_remove(self):
        self.post("save")
        self.assertIn("Remove the address", self.get("/bambuddy")[1])
        where, _b = self.post("remove")
        self.assertIn("Removed", where)
        self.assertNotIn("bambuddy", config_store.load())

    @unittest.skipIf(os.name == "nt", "Windows protects the folder instead")
    def test_other_users_cannot_read_the_settings_file(self):
        config_store.CONFIG_PATH.chmod(0o644)
        self.post("save")
        self.assertEqual(
            stat.S_IMODE(config_store.CONFIG_PATH.stat().st_mode), 0o600)


class TestButtonTests(ConnectionCase):

    def test_it_works(self):
        where, _b = self.post()
        self.assertIn("The test worked. Bambuddy 1.3.1 answered. It accepted "
                      "the API key. Its printer is Mini.", where)
        self.assertIn("cannot tell whether the key also has Manage Library "
                      "and Manage Queue", where)
        self.assertEqual({m for m, _p, _k in self.fake.requests}, {"GET"})

    def test_the_key_goes_only_where_it_is_needed(self):
        self.post()
        self.assertEqual([p for _m, p, k in self.fake.requests if k],
                         ["/api/v1/printers/"])

    def test_several_printers_and_none(self):
        self.fake.printers.append({"id": 2, "name": "Büro & Co"})
        self.assertIn("Its 2 printers are Mini, Büro & Co.", self.post()[0])
        self.fake.printers.clear()
        self.assertIn("no printer", self.post()[0])

    def test_without_sign_in_no_key_is_needed(self):
        self.fake.sign_in = False
        where, _b = self.post(key="")
        self.assertIn("The test worked.", where)
        self.assertIn("Sign-in is off", where)
        self.assertNotIn(ACCESS_CODE, where + diagnostics.read_recent())

    def test_key_problems(self):
        self.assertIn("did not accept the API key",
                      self.post(key="bb_wrong")[0])
        self.fake.permissions.remove("can_read_status")
        self.assertIn("allow the key Read Status", self.post()[0])
        self.request("POST", "/bambuddy", action="remove")
        self.assertIn("It needs an API key", self.post(key="")[0])

    def test_a_failed_test_keeps_what_was_saved(self):
        where, _b = self.post(key="bb_wrong")
        self.assertIn("Saved.", where)
        self.assertIn("The test did not work.", where)
        self.assertEqual(self.saved()[1], "bb_wrong")

    def test_another_server_never_sees_the_key(self):
        first = "/api/v1/updates/version"
        for answer in ((200, {}, b"<html>A router</html>"),
                       (200, {}, b"[1]"), (200, {}, b"\xff\xfe"),
                       (404, {}, b"")):
            self.fake.instead[first] = answer
            self.assertIn("it is not Bambuddy", self.post()[0], answer)
        self.assertEqual({k for _m, _p, k in self.fake.requests}, {None})

    def test_a_redirect_is_not_followed(self):
        other = FakeBambuddy()
        self.addCleanup(other.close)
        self.fake.instead["/api/v1/printers/"] = (
            307, {"Location": other.address + "/api/v1/printers/"}, b"")
        self.assertIn("leads on to another one", self.post()[0])
        self.assertEqual(other.requests, [])

    def test_a_proxy_is_not_used(self):
        with mock.patch.dict(os.environ,
                             {"http_proxy": "http://127.0.0.1:1"}):
            self.assertIn("The test worked.", self.post()[0])

    def test_an_error_in_bambuddy(self):
        self.fake.instead["/api/v1/printers/"] = (503, {}, b"")
        self.assertIn("answered with error 503", self.post()[0])

    def test_nobody_there(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            address = f"http://127.0.0.1:{s.getsockname()[1]}"
        self.assertIn("could not be reached", self.post(address=address)[0])

    def test_no_answer_in_time(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            with mock.patch.object(bambuddy, "TIMEOUT", 0.2):
                where, _b = self.post(
                    address=f"http://127.0.0.1:{s.getsockname()[1]}")
        self.assertIn("did not answer in time", where)

    def test_https_where_there_is_only_http(self):
        where, _b = self.post(
            address=self.fake.address.replace("http:", "https:"))
        self.assertIn("without the s", where)


if __name__ == "__main__":
    unittest.main()
