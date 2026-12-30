"""Files sent by the browser's file button: reading the form without
holding the files in memory, what is refused, that nothing is left
behind, and the three pages that take files, over HTTP."""

import http.client
import io
import os
import shutil
import socket
import threading
import time
import unittest
import urllib.parse
from collections import namedtuple
from email.message import Message
from pathlib import Path
from unittest import mock

import support  # noqa: F401  (sandboxes APPDATA before app imports)
import config_store
import newjob
import server
import slicer_project
import uploads
from errors import ProjectError

BOUNDARY = "----WebKitFormBoundaryTest"
PRINTER = "Bambu Lab H2C 0.4 nozzle"
STL = newjob.MODEL_SUFFIXES


def form_body(parts):
    """parts: (name, value) for a field, (name, file name, bytes) for a
    file, the way browsers write them."""
    out = b""
    for part in parts:
        out += f'--{BOUNDARY}\r\nContent-Disposition: form-data; ' \
               f'name="{part[0]}"'.encode()
        if len(part) == 3:
            out += (f'; filename="{part[1]}"\r\n'
                    "Content-Type: application/octet-stream").encode()
        out += b"\r\n\r\n"
        out += part[-1] if len(part) == 3 else part[1].encode()
        out += b"\r\n"
    return out + f"--{BOUNDARY}--\r\n".encode()


def form_headers(length):
    return {"Content-Type": f"multipart/form-data; boundary={BOUNDARY}",
            "Content-Length": str(length)}


class Sandboxed(unittest.TestCase):
    def setUp(self):
        self.sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, self.sandbox, ignore_errors=True)
        self.projects = self.sandbox / "projects"
        self.projects.mkdir()

    def wait_until(self, true):
        end = time.monotonic() + 10
        while not true():
            self.assertLess(time.monotonic(), end, "waited too long")
            time.sleep(0.02)

    def assertNothingLeft(self):
        # The server deletes the files just after it has answered.
        self.wait_until(
            lambda: not (self.projects / uploads.FOLDER_NAME).exists())


class TestReading(Sandboxed):
    def receive(self, body, stream=None, length=None, suffixes=STL,
                max_files=5):
        headers = Message()
        for k, v in form_headers(len(body) if length is None
                                 else length).items():
            headers[k] = v
        upload = uploads.Upload()
        self.addCleanup(upload.discard)
        upload.receive(stream or io.BytesIO(body), headers, self.projects,
                       suffixes, max_files)
        return upload

    def test_fields_and_files_arrive_unchanged(self):
        # Contents that look like the form's own marks, too.
        tricky = (b"\r\n--" + BOUNDARY.encode()[:-1] + b"\r\n\r\n--\r\n") * 9
        upload = self.receive(form_body([
            ("printer", "Drücker"), ("files", "a.stl", tricky),
            ("files", "b.STEP", b"x"), ("empty", "")]))
        self.assertEqual(upload.fields, {"printer": ["Drücker"],
                                         "empty": [""]})
        self.assertEqual([f.name for f in upload.files],
                         ["a.stl", "b.STEP"])
        self.assertEqual(upload.files[0].read_bytes(), tricky)
        upload.discard()
        self.assertNothingLeft()

    def test_a_mark_split_between_two_reads_is_found(self):
        body = form_body([("files", "a.stl", b"12345"), ("k", "v")])
        for chunk in (1, 2, 7, 33):
            with self.subTest(chunk=chunk), \
                    mock.patch.object(uploads, "CHUNK", chunk):
                upload = self.receive(body)
                self.assertEqual(upload.files[0].read_bytes(), b"12345")
                self.assertEqual(upload.fields, {"k": ["v"]})

    def test_an_untouched_file_button_is_no_file(self):
        upload = self.receive(form_body([("files", "", b""), ("k", "v")]))
        self.assertEqual(upload.files, [])

    def test_two_files_of_one_name_are_both_kept(self):
        upload = self.receive(form_body([("files", "a.stl", b"1"),
                                         ("files", "a.stl", b"2")]))
        self.assertEqual([(f.name, f.read_bytes()) for f in upload.files],
                         [("a.stl", b"1"), ("a (2).stl", b"2")])

    def test_a_big_file_is_not_held_in_memory(self):
        size = 64 * 1024 * 1024
        head, tail = form_body([("files", "big.stl", b"@")]).split(b"@")

        class Stream:
            def __init__(self):
                self.head, self.zeros = io.BytesIO(head), size
                self.tail = io.BytesIO(tail)

            def read(self, n):
                data = self.head.read(n)
                if not data and self.zeros:
                    data = bytes(min(n, self.zeros))
                    self.zeros -= len(data)
                return data or self.tail.read(n)

        import tracemalloc
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        upload = self.receive(b"", stream=Stream(),
                              length=len(head) + size + len(tail))
        self.assertEqual(upload.files[0].stat().st_size, size)
        self.assertLess(tracemalloc.get_traced_memory()[1], 8 * 1024 * 1024)

    def refused(self, words, body, **kw):
        with self.assertRaisesRegex(ProjectError, words):
            self.receive(body, **kw)
        self.assertNothingLeft()

    def test_refusals_say_why_and_leave_nothing(self):
        one = form_body([("files", "a.stl", b"1")])
        two = form_body([("files", "a.stl", b"1"), ("files", "b.stl", b"2")])
        self.refused("b.exe was not accepted", form_body(
            [("files", "a.stl", b"1"), ("files", "b.exe", b"2")]))
        self.refused("is empty", form_body([("files", "a.stl", b"")]))
        self.refused("at most 1|one file only", two, max_files=1)
        self.refused("incomplete", one[:-30])
        self.refused("too long", form_body(
            [("k", "x" * (uploads.MAX_FIELD_BYTES + 1))]))
        with mock.patch.object(uploads, "MAX_BYTES", 20):
            self.refused("too big", one)

    def test_the_disk_is_never_filled(self):
        usage = namedtuple("usage", "total used free")
        with mock.patch.object(uploads.shutil, "disk_usage", return_value=(
                usage(0, 0, uploads.KEEP_FREE_BYTES + 5))):
            self.refused("not enough free space",
                         form_body([("files", "a.stl", b"1")]))

    def test_a_cancelled_upload_leaves_nothing(self):
        body = form_body([("files", "a.stl", b"1" * 1000)])
        with self.assertRaises(uploads.UploadBroken):
            self.receive(body[:600], length=len(body))
        self.assertNothingLeft()


class TestNames(Sandboxed):
    def test_names_are_made_safe(self):
        for raw, clean in (
                ("Benchy.stl", "Benchy.stl"), ("Schlüssel 2.stl",
                                               "Schlüssel 2.stl"),
                ("../../etc/x.stl", "x.stl"), ("C:\\Models\\y.stl", "y.stl"),
                ('a<b>:"c|?*.stl', "a_b___c___.stl"), ("a\n\0b.stl", "ab.stl"),
                ("..stl", "stl"), ("con.stl", "_con.stl"),
                ("  .hidden.stl. ", "hidden.stl"), ("..", "file")):
            with self.subTest(raw=raw):
                self.assertEqual(uploads.clean_name(raw), clean)
        long = uploads.clean_name("ü" * 400 + ".stl")
        self.assertLessEqual(len(long.encode("utf-8")), 150)
        self.assertTrue(long.endswith(".stl"))

    def test_only_old_leftovers_are_cleared(self):
        root = self.projects / uploads.FOLDER_NAME
        old, new = root / "upload-old", root / "upload-new"
        for folder in (old, new):
            folder.mkdir(parents=True)
            (folder / "a.stl").write_bytes(b"1")
        past = time.time() - uploads.LEFTOVER_SECONDS - 60
        os.utime(old, (past, past))
        uploads.clear_leftovers(self.projects)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())


class HttpCase(Sandboxed):
    names = {"printbox"}

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(config_store, "CONFIG_PATH",
                                  self.sandbox / "config.json")
        patch.start()
        self.addCleanup(patch.stop)
        config_store.save({
            "slicer_exe": str(support.make_fake_orca(self.sandbox)),
            "projects_dir": str(self.projects), "printers": [PRINTER]})
        for key in ("session", "build_job", "slice_job"):
            server.state[key] = None
            self.addCleanup(server.state.__setitem__, key, None)
        self.httpd = server.make_server(0, names=self.names)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever,
                         daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def ask(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            r = conn.getresponse()
            return r.status, dict(r.getheaders()), r.read().decode("utf-8")
        finally:
            conn.close()

    def send(self, path, parts, **headers):
        """The page a form with files leads to, and its message."""
        body = form_body(parts)
        status, got, _b = self.ask("POST", path, body, {
            **form_headers(len(body)), **headers})
        self.assertEqual(status, 303)
        url = urllib.parse.urlparse(got["Location"])
        return url.path, urllib.parse.parse_qs(url.query).get("msg", [""])[0]

    def wait_for_build(self):
        server.state["build_job"].wait(20)


class TestUploadedProject(HttpCase):
    def send_project(self, name="mine.3mf", data=None):
        return self.send("/upload-project", [(
            "files", name, support.TEST_PROJECT.read_bytes()
            if data is None else data)])

    def test_it_is_stored_opened_and_never_replaces_another(self):
        page, msg = self.send_project()
        self.assertEqual(page, "/project/quality")
        self.assertIn("You are editing that copy", msg)
        first = self.projects / "mine.3mf"
        self.assertEqual(server.state["session"].path, first)
        first.write_bytes(b"changed since")
        _page, msg = self.send_project()
        self.assertIn("It is called mine (2).3mf there", msg)
        self.assertEqual(first.read_bytes(), b"changed since")
        self.assertEqual(server.state["session"].path,
                         self.projects / "mine (2).3mf")
        self.assertNothingLeft()

    def test_a_name_a_running_build_will_write_is_left_alone(self):
        job = mock.Mock(status="running", target=self.projects / "mine.3mf")
        server.state["build_job"] = job
        self.send_project()
        self.assertFalse(job.target.exists())

    def test_a_file_that_is_no_project_is_not_kept(self):
        page, msg = self.send_project(data=b"not a zip")
        self.assertEqual(page, "/files")
        self.assertIn("was not kept", msg)
        self.assertNothingLeft()
        self.assertEqual(list(self.projects.iterdir()), [])
        self.assertIsNone(server.state["session"])

    def test_a_model_is_refused_here(self):
        page, msg = self.send_project(name="a.stl")
        self.assertEqual(page, "/files")
        self.assertIn("only 3MF files", msg)

    def test_the_page_says_which_copy_is_edited(self):
        body = self.ask("GET", "/files")[2]
        self.assertIn('action="/upload-project"', body)
        self.assertIn("copy is the one you edit", body)

    def test_nothing_chosen_is_asked_for(self):
        page, msg = self.send_project(name="", data=b"")
        self.assertEqual(page, "/files")
        self.assertIn("Choose a project file", msg)


class TestWithoutServerMode(HttpCase):
    names = None

    def test_projects_are_opened_where_they_are(self):
        self.assertNotIn("/upload-project", self.ask("GET", "/files")[2])
        _page, msg = self.send("/upload-project", [
            ("files", "a.3mf", b"1")])
        self.assertIn("takes no files", msg)
        self.assertEqual(list(self.projects.iterdir()), [])

    def test_models_are_uploaded_here_too(self):
        body = self.ask("GET", "/start")[2]
        self.assertIn('type="file"', body)
        self.assertIn("multiple", body)
        self.assertIn('for="model-files"', body)

    def test_other_websites_cannot_upload(self):
        body = form_body([("files", "a.stl", b"1")])
        status, _h, _b = self.ask("POST", "/new-job", body, {
            **form_headers(len(body)), "Origin": "http://evil.example"})
        self.assertEqual(status, 403)
        self.assertNothingLeft()


class TestUploadedModels(HttpCase):
    def new_job(self, *files, builder=None, path="", name="Vase",
                **headers):
        """Post the Start page's form with a stand-in for the build."""
        seen = {}

        def build(_exe, _printer, models, target, saved=None):
            seen["models"] = [(m.name, m.read_bytes()) for m in models]
            if builder:
                builder()
            shutil.copy2(support.TEST_PROJECT, target)
            return ["Built."]
        with mock.patch.object(newjob, "create_from_presets", build):
            answer = self.send("/new-job", [
                ("project_name", name), ("printer", PRINTER),
                *[("files", n, d) for n, d in files],
                ("model_path", path)], **headers)
            if server.state["build_job"]:
                self.wait_for_build()
        return answer, seen.get("models")

    def test_several_files_make_one_project(self):
        (page, _msg), models = self.new_job(("a.stl", b"1"), ("b.obj", b"2"))
        self.assertEqual(page, "/building")
        self.assertEqual(models, [("a.stl", b"1"), ("b.obj", b"2")])
        job = server.state["build_job"]
        self.assertEqual(job.model_name, "a.stl and 1 more file")
        self.assertEqual(job.target, self.projects / "Vase.3mf")
        self.assertNothingLeft()

    def test_a_typed_path_still_works_and_joins_the_files(self):
        typed = self.sandbox / "typed.stl"
        typed.write_bytes(b"3")
        _a, models = self.new_job(("a.stl", b"1"), path=str(typed))
        self.assertEqual([n for n, _d in models], ["a.stl", "typed.stl"])
        self.assertTrue(typed.exists())

    def test_a_failed_build_leaves_no_upload(self):
        def fail():
            raise ProjectError("The engine said no.")
        self.new_job(("a.stl", b"1"), builder=fail)
        self.assertEqual(server.state["build_job"].status, "failed")
        self.assertNothingLeft()

    def test_no_file_and_no_path_is_asked_for(self):
        (page, msg), _m = self.new_job(("", b""))
        self.assertEqual(page, "/start")
        self.assertIn("Choose a model file first", msg)

    def test_a_wrong_file_is_explained_on_the_page_it_came_from(self):
        (page, msg), _m = self.new_job(("a.exe", b"1"))
        self.assertEqual(page, "/start")
        self.assertIn("a.exe was not accepted", msg)
        self.assertNothingLeft()

    def test_the_script_is_told_where_to_go(self):
        body = form_body([("project_name", "Vase"), ("files", "a.exe", b"1")])
        status, _h, answer = self.ask("POST", "/new-job", body, {
            **form_headers(len(body)), "X-Upload-Script": "1"})
        self.assertEqual(status, 200)
        self.assertIn('{"next": "/start?name=Vase&msg=', answer)

    def test_a_bad_name_is_refused_before_a_file_is_stored(self):
        (self.projects / "vase.3mf").write_bytes(b"mine")
        (page, msg), models = self.new_job(("a.stl", b"1"))
        self.assertIsNone(models)
        self.assertEqual(page, "/start")
        self.assertIn("already a project called vase", msg)
        self.assertIn("Choose the model files on this computer again", msg)
        self.assertEqual((self.projects / "vase.3mf").read_bytes(), b"mine")
        self.assertNothingLeft()

    def test_other_pages_answer_during_an_upload(self):
        body = form_body([("project_name", "Vase"), ("files", "a.stl", b"1" * (3 * uploads.CHUNK))])
        head = ("POST /new-job HTTP/1.1\r\nHost: 127.0.0.1\r\n" + "".join(
            f"{k}: {v}\r\n" for k, v in form_headers(len(body)).items())
            + "\r\n").encode()
        with socket.create_connection(("127.0.0.1", self.port)) as s:
            s.sendall(head + body[:2 * uploads.CHUNK])
            root = self.projects / uploads.FOLDER_NAME
            self.wait_until(lambda: list(root.glob("*/a.stl")))
            # A post needs the lock.
            self.assertEqual(self.ask("POST", "/diagnostics/clear", "")[0],
                             303)
        # The browser is gone: what had arrived goes too.
        self.wait_until(lambda: not root.exists())
        self.assertIsNone(server.state["build_job"])


class TestAddingModels(HttpCase):
    def setUp(self):
        super().setUp()
        project = self.projects / "open.3mf"
        shutil.copy2(support.TEST_PROJECT, project)
        server.state["session"] = slicer_project.ProjectSession(project)

    def test_all_files_go_in_as_one_change(self):
        seen = []

        def add(models, _exe, plate):
            seen.append(([Path(m).read_bytes() for m in models], plate))
            return ["a.stl", "b.stl"], []
        with mock.patch.object(server.state["session"], "stage_add_model",
                               add):
            page, msg = self.send("/project/placement", [
                ("addmodel__1", ""), ("files", "a.stl", b"1"),
                ("files", "b.stl", b"2"), ("add_model", "1")])
        self.assertEqual(page, "/project/placement")
        self.assertIn("a.stl, b.stl will be added", msg)
        self.assertEqual(seen, [([b"1", b"2"], "1")])
        self.assertNothingLeft()

    def test_the_file_button_has_a_form_of_its_own(self):
        body = self.ask("GET", "/project/placement")[2]
        self.assertIn('id="f-addfiles__1"', body)
        self.assertEqual(body.count('form="add-model-form-1"'), 3)
        # Forms cannot be nested: it starts after the page's own ends.
        own = body.index('<form method="post" action="/project/placement">')
        self.assertLess(body.index("</form>", own),
                        body.index('<form id="add-model-form-1"'))

    def test_without_an_open_project_nothing_is_taken(self):
        server.state["session"] = None
        page, msg = self.send("/project/placement", [
            ("files", "a.stl", b"1"), ("add_model", "1")])
        self.assertEqual(page, "/")
        self.assertIn("No project is open", msg)
        self.assertNothingLeft()


if __name__ == "__main__":
    unittest.main()
