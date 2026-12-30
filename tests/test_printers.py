"""First-run setup and the printer list, over real HTTP."""

import http.client
import os
import re
import shutil
import sys
import threading
import unittest
import urllib.parse
from http.server import ThreadingHTTPServer
from unittest import mock

import support
import config_store
import newjob
import orca_program
import server

X1C = "Bambu Lab X1 Carbon 0.4 nozzle"
H2C = "Bambu Lab H2C 0.4 nozzle"
CUSTOM = "My Custom Printer 0.4 nozzle"


class Case(unittest.TestCase):

    def setUp(self):
        self.sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, self.sandbox, ignore_errors=True)
        self.exe = support.make_fake_orca(self.sandbox)
        self.projects = self.sandbox / "projects"
        for patch in (
                mock.patch.dict(os.environ,
                                {"APPDATA": str(self.sandbox / "AppData")}),
                mock.patch.object(config_store, "CONFIG_PATH",
                                  self.sandbox / "config.json"),
                mock.patch.object(orca_program, "detect_exe",
                                  lambda: str(self.exe))):
            patch.start()
            self.addCleanup(patch.stop)
        server.state["session"] = None
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)

    def configured(self, **extra):
        config_store.save({"slicer_exe": str(self.exe),
                           "projects_dir": str(self.projects), **extra})

    def request(self, method, url, **form):
        """(where it leads or None, the body)"""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            conn.request(method, url,
                         urllib.parse.urlencode(form) if form else None,
                         {"Content-Type":
                          "application/x-www-form-urlencoded"})
            r = conn.getresponse()
            where = r.getheader("Location")
            return (urllib.parse.unquote_plus(where) if where else None,
                    r.read().decode("utf-8"))
        finally:
            conn.close()

    def get(self, url):
        return self.request("GET", url)

    def listed(self, body):
        return re.findall(r'type="radio" name="printer" value="([^"]+)"',
                          body)


class SetupTests(Case):

    def test_a_first_run_goes_setup_printers_tour(self):
        self.assertEqual(self.get("/")[0], "/setup")
        self.assertEqual(self.get("/printers")[0], "/setup")
        _w, body = self.get("/setup")
        self.assertIn(f'value="{self.exe}"', body)
        where, _b = self.request("POST", "/setup", slicer_exe="",
                                 projects_dir=str(self.projects))
        self.assertTrue(where.startswith("/printers?msg="), where)
        self.assertEqual(config_store.load()["slicer_exe"], str(self.exe))
        self.assertTrue(self.projects.is_dir())
        self.request("POST", "/printers", action="add", printer=X1C)
        _w, body = self.get("/printers")
        self.assertIn('href="/tour?first=1"', body)

    def test_a_wrong_program_is_refused_and_nothing_is_saved(self):
        other = self.sandbox / "notepad.exe"
        other.write_bytes(b"")
        where, _b = self.request("POST", "/setup", slicer_exe=str(other),
                                 projects_dir=str(self.projects))
        self.assertTrue(where.startswith("/setup?msg="))
        self.assertIn("not OrcaSlicer's program", where)
        self.assertEqual(config_store.load(), {})
        _w, body = self.get(where.replace(" ", "+"))
        self.assertIn("not OrcaSlicer&#x27;s program", body)

    def test_a_missing_program_is_refused(self):
        where, _b = self.request("POST", "/setup",
                                 slicer_exe=str(self.sandbox / "gone"),
                                 projects_dir=str(self.projects))
        self.assertIn("was not found", where)


class PrinterListTests(Case):

    def setUp(self):
        super().setUp()
        self.configured(tour_seen=True)

    def test_every_maker_is_offered_and_nothing_listed_unasked(self):
        _w, body = self.get("/printers")
        self.assertIn('<option value="BBL">Bambu Lab (2)</option>', body)
        self.assertIn('value="Custom"', body)
        self.assertIn("3 printers", body)
        self.assertEqual(self.listed(body), [])

    def test_a_maker_and_a_search_narrow_the_list(self):
        self.assertEqual(self.listed(self.get("/printers?maker=BBL")[1]),
                         [H2C, X1C])
        self.assertEqual(self.listed(self.get("/printers?q=0.4")[1]),
                         [H2C, X1C, CUSTOM])
        _w, body = self.get("/printers?maker=BBL&q=carbon+x1")
        self.assertEqual(self.listed(body), [X1C])
        self.assertIn(" checked>", body)     # the only match is chosen
        _w, body = self.get("/printers?maker=BBL&q=custom")
        self.assertIn("No printer from Bambu Lab matching custom", body)

    def test_a_long_search_is_cut_short_and_says_so(self):
        with mock.patch.object(server.Handler, "MAX_MATCHES", 2):
            _w, body = self.get("/printers?q=nozzle")
        self.assertEqual(len(self.listed(body)), 2)
        self.assertIn("3 printers matching nozzle", body)
        self.assertIn("These are the first 2", body)

    def test_adding_and_removing(self):
        where, _b = self.request("POST", "/printers", action="add",
                                 printer=CUSTOM, maker="Custom", q="")
        self.assertIn(f"{CUSTOM} was added", where)
        self.assertEqual(config_store.load()["printers"], [CUSTOM])
        self.assertIn(f"Remove {CUSTOM}", self.get("/printers")[1])
        self.assertIn(CUSTOM, self.get("/")[1])
        where, _b = self.request("POST", "/printers", action="add",
                                 printer=CUSTOM)
        self.assertIn("already one of yours".replace("yours", "your"), where)
        self.request("POST", "/printers", action="remove", printer=CUSTOM)
        self.assertEqual(config_store.load()["printers"], [])

    def test_no_choice_and_an_unknown_printer_are_refused(self):
        where, _b = self.request("POST", "/printers", action="add",
                                 maker="BBL", q="x1")
        self.assertIn("/printers?maker=BBL&q=x1&msg=Choose a printer", where)
        where, _b = self.request("POST", "/printers", action="add",
                                 printer="Toaster")
        self.assertIn("no printer named Toaster", where)
        self.assertNotIn("printers", config_store.load())

    def test_printers_saved_in_orcaslicer_are_offered(self):
        folder = (self.sandbox / "AppData" / "OrcaSlicer" / "user"
                  / "default" / "machine")
        (folder / "My X1C.json").write_text(
            '{"name": "My X1C", "inherits": "' + X1C + '"}',
            encoding="utf-8")
        _w, body = self.get("/printers?maker=user")
        self.assertEqual(self.listed(body), ["My X1C"])

    def test_a_missing_library_is_explained(self):
        shutil.rmtree(self.exe.parent / "resources")
        _w, body = self.get("/printers")
        self.assertIn("preset library was not found", body)

    def test_the_page_is_labelled(self):
        self.configured(printers=[X1C], tour_seen=True)
        _w, body = self.get("/printers?maker=BBL")
        self.assertEqual(body.count("<h1"), 1)
        for field in ("maker", "q"):
            self.assertIn(f'<label for="{field}">', body)
        self.assertIn('<h2 id="found" tabindex="-1">2 printers from Bambu',
                      body)
        self.assertIn("<legend>Printer and nozzle size</legend>", body)


class StartPageTests(Case):

    def test_without_a_printer_it_leads_to_the_list(self):
        self.configured()
        _w, body = self.get("/start")
        self.assertIn('href="/printers"', body)
        self.assertNotIn('action="/new-job"', body)

    def test_the_last_used_printer_is_chosen(self):
        self.configured(printers=[H2C, X1C], last_printer=X1C)
        _w, body = self.get("/start")
        self.assertIn(f'value="{X1C}" checked', body)
        self.assertNotIn(f'value="{H2C}" checked', body)

    def test_a_problem_with_the_name_keeps_what_was_typed(self):
        self.configured(printers=[H2C, X1C])
        self.projects.mkdir()
        (self.projects / "Vase.3mf").write_bytes(b"x")
        model = self.sandbox / "part.stl"
        model.write_bytes(b"\0" * 84)
        for name, problem in (("vase", "already a project called Vase"),
                              ("a:b", "cannot contain: colon"),
                              (" ", "Type a name")):
            where, _b = self.request("POST", "/new-job", project_name=name,
                                     printer=X1C, model_path=str(model))
            self.assertTrue(where.startswith("/start?"), where)
            _w, body = self.get(where.replace(" ", "%20"))
            field = re.search(r'<input[^>]*id="project-name"[^>]*>', body)[0]
            self.assertIn(f'value="{name.strip()}"', field)
            self.assertIn('aria-invalid="true" autofocus', field)
            self.assertRegex(body, 'id="project-name-problem">[^<]*'
                             + problem)
            self.assertIn(f'value="{X1C}" checked', body)
            self.assertIn(f'value="{model}"', body)
            _w, body = self.get("/api/project-name?name="
                                + urllib.parse.quote(name))
            self.assertIn(problem, body)
        self.assertEqual([p.name for p in self.projects.iterdir()],
                         ["Vase.3mf"])

    def test_the_name_starts_empty_and_is_required(self):
        self.configured(printers=[X1C])
        _w, body = self.get("/start")
        field = re.search(r'<input[^>]*id="project-name"[^>]*>', body)[0]
        self.assertIn('value=""', field)
        self.assertIn("required", field)
        self.assertNotIn("autofocus", field)
        self.assertIn('<label for="project-name">', body)
        self.assertLess(body.index('name="project_name"'),
                        body.index('type="file"'))
        self.assertIn('{"problem": ""}',
                      self.get("/api/project-name?name=New")[1])

    def test_a_job_on_a_new_printer_starts_from_its_presets(self):
        self.configured(printers=[H2C, X1C])
        script = support.make_fake_export(self.sandbox)
        model = self.sandbox / "part.stl"
        model.write_bytes(b"\0" * 84)
        with mock.patch.object(
                newjob, "build_from_presets_command",
                lambda exe, m, p, f, models, out:
                [sys.executable, str(script), out,
                 str(support.ORCA_PROJECT)]):
            where, _b = self.request("POST", "/new-job", project_name="part",
                                     printer=X1C, model_path=str(model))
            self.assertEqual(where, "/building")
            server.state["build_job"].wait(60)
        where, _b = self.get("/building")
        self.assertIn("on OrcaSlicer's own presets for", where)
        self.assertEqual(config_store.load()["last_printer"], X1C)
        self.request("POST", "/project/close", x="")


if __name__ == "__main__":
    unittest.main()
