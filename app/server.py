"""server.py - Orca-Accessible-Wrapper's local web server and routing.

A small stdlib HTTP server, bound to 127.0.0.1 unless server mode is
told to listen on the network (servermode.py). Every screen is an
ordinary GET page; every action is an ordinary POST followed by a
redirect carrying a plain-language status message, which the next page
announces through its live region. That pattern - post, redirect,
announce - is what keeps the whole app sturdy for screen readers.

Routes:
  GET  /                    home (or setup on first run)
  GET/POST /setup           first-run setup / settings
  GET/POST /printers        your printers, and every printer OrcaSlicer
                            supports to choose from
  GET/POST /bambuddy        Bambuddy's address and API key, and a test
  GET  /start               the new-job page: printer and model file
  POST /new-job             start building a project from model files,
                            uploaded or by path (no GUI), in the background
  GET  /building            the build's progress page (JS polls
                            /api/build); opens the project when built
  GET  /api/build           build job status as JSON
  POST /building/cancel     stop the running build
  GET  /files               open-a-project page
  POST /open                open a given project path
  POST /upload-project      server mode: store an uploaded project in the
                            projects folder and open it
  GET/POST /project/<tab>   the editor: quality strength support adhesion
                            filaments placement all review
  GET/POST /project/setting/<key>   one setting's edit page
  POST /project/discard     drop one staged change
  GET/POST /project/save-settings   keep the settings under a name
  POST /project/use-settings   stage saved settings on the open project
  GET  /saved-settings      the saved settings, to rename or delete
  GET/POST /saved-settings/<id>   one of them
  POST /project/save        write the file (backup + verify)
  GET  /project/slice       the Slice page: warnings and Slice now
  POST /project/slice       start a headless slice of the saved file
  GET  /project/slicing     slicing progress page (JS polls /api/slice)
  GET  /api/slice           slice job status as JSON
  POST /project/slice-cancel   stop the running slice
  GET  /project/slice-report   the plain-language slice report
  GET  /project/gcode       download one plate's G-code (?plate=N)
  GET  /project/sliced-file download the file the engine wrote
  GET/POST /project/bambuddy   what would be sent to Bambuddy, and into
                            which AMS slots; the POST sends it
  POST /project/close       close the project
  GET  /static/<file>       stylesheet and the one script
"""

import datetime
import ipaddress
import json
import secrets
import shutil
import tempfile
import threading
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import bambuddy
import build_job
import config_store
import diagnostics
import filedialog
import geometry
import newjob
import orca_engine
import orca_presets
import orca_program
import preflight
import preview
import saved_settings
import send_print
import settings_catalog
import slicer_project
import toolpath
import uploads
import viewport
import webui
from errors import ProjectError

STATIC_DIR = Path(__file__).resolve().parent / "static"

# The names this server answers to; anything else in a Host header
# is a request that was not meant for Orca-Accessible-Wrapper's own window.
LOCAL_HOSTS = ("127.0.0.1", "localhost")

# The forms that take files: where the page with the form is, the files
# accepted there and how many at once.
UPLOAD_FORMS = {
    "new-job": ("/start", newjob.MODEL_SUFFIXES, uploads.MAX_FILES),
    "project/placement": ("/project/placement", newjob.MODEL_SUFFIXES,
                          uploads.MAX_FILES),
    "upload-project": ("/files", {".3mf"}, 1),
}

# A form without files is read into memory, so it cannot be endless.
MAX_FORM_BYTES = 16 * 1024 * 1024

# One user, one machine, one open project: module-level state is right.
state = {
    "session": None,          # the open project session, or None
    "lock": threading.Lock(), # serialises project mutations
    "slice_job": None,
    "build_job": None,        # the running/latest new-job BuildJob
    "sends": {},              # the newest pages for sending, see _get_send
    "preview": preview.PreviewCache(),        # the running/latest engine SliceJob
}


def match_names(names, query):
    """Case-insensitive multi-word search: every word must appear."""
    terms = query.lower().split()
    return [n for n in names if all(t in n.lower() for t in terms)]


class Handler(BaseHTTPRequestHandler):
    server_version = "Orca-Accessible-Wrapper"

    # The files that came with this request, while it is handled.
    _upload = None

    # Silence per-request console noise; errors still surface normally.
    def log_message(self, fmt, *args):
        pass

    # ------------------------------------------------------- plumbing

    def _send_html(self, html, code=200):
        data = html.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, obj):
        data = json.dumps(obj).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_bytes(self, data, content_type):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, location, msg=None):
        if msg:
            sep = "&" if "?" in location else "?"
            location = location + sep + "msg=" + urllib.parse.quote(msg)
        if self.headers.get("X-Upload-Script"):
            # app.js sent the files and goes to the page itself. Following
            # a redirect would load the page twice, and a finished build
            # shows its result only once.
            return self._send_json({"next": location})
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _form(self):
        """Parse a POST body into {name: [values...]}."""
        if self._upload is not None:
            return self._upload.fields
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= length <= MAX_FORM_BYTES:
            raise ProjectError("The form was too long to be read.")
        body = self.rfile.read(length).decode("utf-8")
        return urllib.parse.parse_qs(body, keep_blank_values=True)

    def _query(self):
        return urllib.parse.parse_qs(
            urllib.parse.urlparse(self.path).query, keep_blank_values=True
        )

    def _path_parts(self):
        return urllib.parse.urlparse(self.path).path.strip("/").split("/")

    # ------------------------------------------- who is asking?
    #
    # The server normally listens on 127.0.0.1 only, but a web page
    # open in the user's browser can still address it - browsers let any site send
    # form submissions to localhost, and DNS rebinding lets a site's own
    # name resolve to 127.0.0.1. Two checks close both doors, using the
    # headers browsers always attach: every request must name THIS
    # server in Host, and every POST must come from the app's own
    # origin (Origin / Referer / Sec-Fetch-Site). A client that sends
    # none of the origin headers is not a browser doing a cross-site
    # post (browsers always send Origin on those), so it is let through
    # - that keeps the test suite and curl usable.
    #
    # In server mode the browser is on another machine, so the server
    # also answers to its machine's names and to any plain IP address:
    # rebinding needs a NAME the attacker controls, so an address in
    # Host always means the user's browser went there itself. The port
    # may differ too (a forwarded port), and a post's origin must be
    # exactly the address the request was sent to.

    def _server_names(self):
        """The machine's names in server mode, otherwise None (also on
        the plain servers the tests put behind this handler)."""
        return getattr(self.server, "names", None)

    def _own_origins(self):
        if self._server_names() is not None:
            # Already checked by _host_is_this_server.
            return {"http://"
                    + (self.headers.get("Host") or "").strip().lower()}
        port = self.server.server_address[1]
        return {f"http://{h}:{port}" for h in LOCAL_HOSTS}

    def _host_is_this_server(self):
        host = (self.headers.get("Host") or "").strip().lower()
        if self._server_names() is not None:
            return _names_this_machine(host, self._server_names())
        if ":" in host:
            name, _, port = host.rpartition(":")
        else:
            name, port = host, "80"
        return (name in LOCAL_HOSTS
                and port == str(self.server.server_address[1]))

    def _post_is_from_own_page(self):
        site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if site and site not in ("same-origin", "none"):
            return False
        own = self._own_origins()
        origin = self.headers.get("Origin")
        if origin is not None:
            return origin.strip().lower().rstrip("/") in own
        referer = (self.headers.get("Referer") or "").strip().lower()
        if referer:
            return any(referer == o or referer.startswith(o + "/")
                       for o in own)
        return True

    def _refuse(self, why):
        """403 with a plain-words page; the attempt goes to the log."""
        diagnostics.log(
            f"Refused a request that did not come from Orca-Accessible-Wrapper's own "
            f"window ({why}; Host: {self.headers.get('Host')!r}, Origin: "
            f"{self.headers.get('Origin')!r}, path: {self.path})")
        if self._server_names() is not None:
            return self._send_error_page(webui.page(
                "Request refused",
                "<h1>Request refused</h1>"
                "<p>This request came from another website, or used a name "
                "for this server that Orca-Accessible-Wrapper does not know, so nothing "
                "was done.</p>"
                "<p>If you typed the address yourself, use the server's IP "
                "address instead, or start Orca-Accessible-Wrapper with --allow-host "
                "followed by the name you used.</p>"), code=403)
        self._send_error_page(webui.page(
            "Request refused",
            "<h1>Request refused</h1>"
            "<p>Orca-Accessible-Wrapper only accepts requests from its own window. "
            "This one arrived from somewhere else - typically another "
            "website open in a browser trying to reach Orca-Accessible-Wrapper on "
            "this computer - so nothing was done.</p>"
            "<p>If you were using Orca-Accessible-Wrapper normally when you saw this, "
            "open it again from the Start menu; the attempt was recorded "
            "on the Diagnostics page.</p>"), code=403)

    def _msg(self):
        vals = self._query().get("msg")
        return vals[0] if vals else None

    def _need_session(self):
        """The open project, or None after redirecting home."""
        if state["session"] is None:
            self._redirect("/", msg="No project is open. Start a print job "
                                    "or open a project file first.")
            return None
        return state["session"]

    # ------------------------------------------------------------ GET

    def do_GET(self):
        try:
            if not self._host_is_this_server():
                return self._refuse("the Host header names another server")
            self._route_get()
        except ConnectionError:
            # The browser gave up on this request (closed tab, aborted
            # navigation). Nothing can be sent to it and nothing is
            # wrong server-side - the waiting page retries on its own.
            pass
        except ProjectError as e:
            diagnostics.log(f"Problem shown to the user: {e}")
            self._send_error_page(webui.page(
                "Problem", f"<h1>Problem</h1>"
                f"<p>{webui.esc(str(e))}</p>"
                '<p><a href="/">Home</a></p>'))
        except Exception as e:  # never a blank screen or silent death
            self._send_unexpected_error_page(e, "showing a page")

    def _send_unexpected_error_page(self, exc, doing_what):
        """The safety net for bugs: plain words on screen, the full
        technical traceback in the diagnostics log."""
        context = f"{doing_what} ({self.path})"
        diagnostics.log_exception(context, exc)
        self._send_error_page(webui.page(
            "Unexpected problem",
            "<h1>Unexpected problem</h1>"
            f"<p>Orca-Accessible-Wrapper hit an internal error while {webui.esc(doing_what)}. "
            "This is a bug in Orca-Accessible-Wrapper, not a mistake on your part.</p>"
            "<p>Your project file on disk was not changed by this - "
            "changes are only ever written when a save reports success.</p>"
            "<p>The technical details were written to the diagnostics "
            "log, so the problem can be reported and fixed.</p>"
            '<p><a href="/diagnostics">Open the diagnostics page</a></p>'
            '<p><a href="/">Home</a></p>'),
            code=500)

    def _send_error_page(self, html, code=200):
        """Send an error page, tolerating a browser that already left."""
        try:
            self._send_html(html, code=code)
        except ConnectionError:
            pass

    def _route_get(self):
        parts = self._path_parts()
        config = config_store.load()

        # Static files.
        if parts[0] == "static" and len(parts) == 2:
            return self._serve_static(parts[1])

        # First run: everything funnels into setup until it is complete.
        if not config_store.is_complete(config) and parts != ["setup"]:
            return self._redirect("/setup")

        if parts == [""]:
            return self._send_html(webui.render_home(
                self._recent_entries(config), config.get("printers", []),
                msg=self._msg()))
        if parts == ["tour"]:
            first = self._query().get("first", [""])[0] == "1"
            return self._send_html(webui.render_tour(
                first=first, msg=self._msg()))

        if parts == ["setup"]:
            return self._send_html(webui.render_setup(
                config, orca_program.detect_exe(),
                str(config_store.DEFAULT_PROJECTS_DIR),
                configured=config_store.is_complete(config),
                msg=self._msg()))

        if parts == ["printers"]:
            return self._get_printers(config)

        if parts == ["bambuddy"]:
            address, key = bambuddy.settings(config)
            return self._send_html(webui.render_bambuddy(
                address, bool(address), bool(key), msg=self._msg()))

        if parts[0] == "saved-settings":
            return self._get_saved_settings(parts)

        if parts == ["start"]:
            return self._get_start(config)

        if parts in (["api", "toolpath"], ["api", "toolpath-facts"]):
            # The sliced preview's data (Phase V): the binary segment
            # blob, or the JSON facts the page was rendered from. A
            # parse still running answers with its status.
            entry = self._preview_entry(config)
            if entry is None:
                return self._send_json({"error": "Nothing has been sliced "
                                        "yet."})
            if entry["status"] != "ready":
                return self._send_json({"error": entry["error"] or
                                        "The preview is still being "
                                        "prepared.",
                                        "status": entry["status"]})
            if parts[1] == "toolpath":
                return self._send_bytes(entry["payload"],
                                        "application/octet-stream")
            return self._send_json(entry["facts"])

        if parts == ["api", "scene"]:
            # The 3D view's description of the open project (Phase IV):
            # plates, keep-out corner, and the shown plate's objects at
            # their EFFECTIVE placement. JSON, so the page script can
            # draw it; no session means nothing to draw.
            session = state["session"]
            if session is None:
                return self._send_json({"error": "No project is open."})
            query = self._query()
            plate = query.get("plate", [""])[0]
            every = query.get("all", [""])[0] == "1"
            return self._send_json(viewport.scene(
                session, plate_id=plate or None, all_plates=every))

        if len(parts) == 3 and parts[:2] == ["api", "mesh"]:
            session = state["session"]
            if session is None:
                return self._send_json({"error": "No project is open."})
            objectid = parts[2]
            if objectid not in {o["id"] for o in session.objects()}:
                return self._send_json({"error": "No such object."})
            blob = viewport.mesh_bytes(session, objectid)
            if blob is None:
                return self._send_json({"error": "No readable mesh."})
            return self._send_bytes(blob, "application/octet-stream")

        if parts == ["api", "build"]:
            job = state["build_job"]
            if job is None:
                return self._send_json({"status": "none"})
            return self._send_json({
                "status": job.status,
                "elapsed": job.elapsed(),
                "text": job.describe(),
                "next": None if job.status == "running" else "/building",
            })

        if parts == ["api", "project-name"]:
            problem = ""
            if config.get("projects_dir"):
                try:
                    newjob.project_target(config["projects_dir"], self._query(
                        ).get("name", [""])[0])
                except newjob.NameProblem as e:
                    problem = str(e)
            return self._send_json({"problem": problem})

        if parts == ["building"]:
            return self._get_building(config)

        if parts == ["api", "slice"]:
            job = state["slice_job"]
            if job is None:
                return self._send_json({"status": "none"})
            return self._send_json({
                "status": job.status,
                "elapsed": job.elapsed(),
                "text": job.describe(),
                "next": (None if job.status == "running"
                         else "/project/slice-report"),
            })

        if parts == ["files"]:
            return self._send_html(webui.render_files(
                config.get("projects_dir", ""),
                self._folder_entries(config),
                server=self._server_names() is not None, msg=self._msg()))

        if parts == ["diagnostics"]:
            return self._send_html(webui.render_diagnostics(
                diagnostics.read_recent(),
                str(diagnostics.log_path()), msg=self._msg()))

        if parts == ["limits"]:
            return self._send_html(webui.render_limits_page())

        if parts[0] == "project":
            return self._route_get_project(parts, config)

        self._redirect("/")

    def _route_get_project(self, parts, config):
        session = self._need_session()
        if not session:
            return
        msg = self._msg()

        if len(parts) == 2 and parts[1] == "unit-question":
            query = self._query()
            key = query.get("key", [""])[0]
            return_to = query.get("return_to", ["/project/quality"])[0]
            if not return_to.startswith("/project/"):
                return_to = "/project/quality"
            return self._send_html(webui.render_unit_question(
                session, key, return_to, msg=msg))

        if len(parts) == 3 and parts[1] == "object":
            objectid = parts[2]
            if objectid not in {o["id"] for o in session.objects()}:
                return self._redirect("/project/placement",
                                      msg=f"No object with id {objectid}.")
            search = self._query().get("q", [""])[0].strip()
            return self._send_html(webui.render_object_page(
                session, objectid, q=search, msg=msg))

        if len(parts) == 3 and parts[1] == "setting":
            key = urllib.parse.unquote(parts[2])
            if key not in session.settings:
                return self._redirect("/project/all",
                                      msg=f"No setting named {key}.")
            return self._send_html(
                webui.render_setting_page(session, key, msg=msg))

        tab = parts[1] if len(parts) > 1 else "quality"
        curated = {tab_id: entries for tab_id, _name, entries
                   in settings_catalog.TABS}
        if tab in curated:
            return self._send_html(webui.render_curated_tab(
                session, tab, curated[tab], msg=msg))
        if tab == "filaments":
            return self._send_html(webui.render_filaments_tab(session, msg=msg))
        if tab == "flushing":
            return self._send_html(webui.render_flushing_page(session, msg=msg))
        if tab == "presets":
            return self._send_html(webui.render_presets_tab(
                session, self._preset_view(session, config), msg=msg))
        if tab == "save-settings":
            return self._get_save_settings(session, msg)
        if tab == "placement":
            return self._send_html(webui.render_placement_tab(
                session, msg=msg,
                server=self._server_names() is not None))
        if tab == "layers":
            return self._get_layers(session, msg)
        if tab == "all":
            q = self._query().get("q", [""])[0]
            return self._send_html(webui.render_all_tab(session, q, msg=msg))
        if tab == "review":
            return self._send_html(webui.render_review(session, msg=msg))
        if tab == "backups":
            return self._send_html(webui.render_backups_tab(session, msg=msg))
        if tab == "slice":
            # Pre-flight warnings are computed from the saved file
            # only once nothing is staged (the page refuses to
            # slice otherwise); an unreadable mesh degrades to no
            # claim inside preflight, never to an error page.
            warnings = None
            if not session.pending:
                warnings = preflight.warnings(session)
            return self._send_html(webui.render_slice(
                session, blocked_by_pending=bool(session.pending), msg=msg,
                warnings=warnings))
        if tab == "preview":
            return self._preview_page(session, config, msg)
        if tab == "slicing":
            job = state["slice_job"]
            if job is None:
                return self._redirect("/project/slice")
            if job.status != "running":
                return self._redirect("/project/slice-report", msg=msg)
            return self._send_html(webui.render_slicing(session, job))
        if tab == "slice-report":
            job = state["slice_job"]
            if job is None:
                return self._redirect("/project/slice")
            if job.status == "running":
                return self._redirect("/project/slicing")
            return self._send_html(webui.render_slice_report(
                session, job, msg=msg, plates=self._sliced_plates(job),
                can_send=bool(bambuddy.settings(config)[0])))
        if tab == "bambuddy":
            return self._get_send(session, config, msg)
        if tab in ("gcode", "sliced-file"):
            return self._send_sliced(session, whole=tab == "sliced-file")
        self._redirect("/project/quality")

    # ----------------------------------------------------------- POST

    def do_POST(self):
        try:
            if not self._host_is_this_server():
                return self._refuse("the Host header names another server")
            if not self._post_is_from_own_page():
                return self._refuse("the post came from another website")
            # The Open dialog waits for the person, so it never holds
            # the lock every other action needs.
            if self._path_parts() == ["browse"]:
                return self._post_browse()
            # Sending a big file takes a while; Send has its own lock.
            if self._path_parts() == ["project", "bambuddy"]:
                return self._post_send()
            # Receiving files can take minutes, so that is done before
            # the lock too.
            if uploads.is_upload(self.headers.get("Content-Type")):
                if not self._receive_upload():
                    return
            with state["lock"]:
                self._route_post()
        except uploads.UploadBroken as e:
            diagnostics.log(f"An upload was cancelled or lost ({e}); "
                            "nothing of it was kept")
        except ConnectionError:
            pass  # browser dropped the connection; see do_GET
        except ProjectError as e:
            # Friendly failure: back to a sensible page with the message.
            diagnostics.log(f"Problem shown to the user: {e}")
            target = "/project/review" if state["session"] else "/"
            try:
                self._redirect(target, msg=f"Problem: {e}")
            except ConnectionError:
                pass
        except Exception as e:
            self._send_unexpected_error_page(e, "carrying out that action")
        finally:
            if self._upload is not None:
                self._upload.discard()

    def _receive_upload(self):
        """Read a form with files into self._upload. False when it was
        refused, which has been answered then."""
        form = "/".join(self._path_parts())
        page, suffixes, max_files = UPLOAD_FORMS.get(form, ("/", (), 0))
        projects_dir = config_store.load().get("projects_dir")
        refusal = ""
        if form not in UPLOAD_FORMS or (form == "upload-project"
                                        and self._server_names() is None):
            refusal = "This page takes no files."
        elif not projects_dir:
            page, refusal = "/setup", "Finish the setup first."
        elif form == "project/placement" and state["session"] is None:
            page, refusal = "/", ("No project is open. Start a print job or "
                                  "open a project file first.")
        elif form == "new-job" and self._build_running():
            page, refusal = "/building", self._build_running()
        check = None
        if form == "new-job":
            def check(fields):
                newjob.project_target(projects_dir,
                                      fields.get("project_name", [""])[0])
        self._upload = uploads.Upload()
        self.connection.settimeout(uploads.STALL_SECONDS)
        try:
            self._upload.receive(self.rfile, self.headers, projects_dir,
                                 suffixes, max_files, refusal, check)
        except ProjectError as e:
            diagnostics.log(f"Upload refused: {e}")
            if page == "/start":
                fields = self._upload.fields
                typed = {**self._start_form(
                    lambda key: fields.get(key, [""])[0].strip()),
                    "files": "1"}
                if isinstance(e, newjob.NameProblem):
                    self._to_start(typed, name_problem=str(e))
                else:
                    self._to_start(typed, msg=f"Problem: {e}")
                return False
            self._redirect(page, msg=f"Problem: {e}")
            return False
        finally:
            self.connection.settimeout(None)
        if self._upload.files:
            diagnostics.log("Uploaded: " + ", ".join(
                f.name for f in self._upload.files))
        return True

    @staticmethod
    def _build_running():
        """Why no other build can start now, or ""."""
        job = state["build_job"]
        if job and job.status == "running":
            return (f"The project {job.name} is still being built - one "
                    "build at a time.")
        return ""

    def _uploaded_files(self):
        return self._upload.files if self._upload is not None else []

    def _post_browse(self):
        """The Browse buttons (app.js): show Windows' Open dialog and
        answer with the chosen path as JSON - "" when cancelled, plus
        a plain-language problem when no dialog could be shown."""
        form = self._form()
        kind = form.get("kind", [""])[0]
        current = form.get("current", [""])[0]
        if kind not in filedialog.KINDS:
            kind = "any"
        try:
            if not filedialog.enabled:
                raise filedialog.DialogUnavailable("Browse is off here")
            path = filedialog.choose(kind, current)
            return self._send_json({"path": path, "problem": ""})
        except filedialog.DialogUnavailable as e:
            diagnostics.log(f"Browse dialog not shown: {e}")
            return self._send_json({"path": "", "problem": (
                "The Windows Open dialog could not be shown, so type "
                "the full path into the field instead.")})

    def _route_post(self):
        parts = self._path_parts()
        config = config_store.load()
        form = self._form()

        def field(name, default=""):
            return form.get(name, [default])[0].strip()

        if parts == ["setup"]:
            return self._post_setup(config, field)
        if parts == ["printers"]:
            return self._post_printers(config, field)
        if parts == ["bambuddy"]:
            return self._post_bambuddy(config, field)
        if parts[0] == "saved-settings" and len(parts) == 2:
            return self._post_saved_settings(parts[1], field)
        if parts == ["tour", "done"]:
            config["tour_seen"] = True
            config_store.save(config)
            return self._redirect("/", msg=(
                "Orca-Accessible-Wrapper is ready. Help and tour in the top "
                "navigation brings the tour back any time."))
        if parts == ["open"]:
            return self._open_project(field("path"), config)

        if parts == ["upload-project"]:
            return self._post_upload_project(config)

        if parts == ["new-job"]:
            return self._post_new_job(config, field)

        if parts == ["building", "cancel"]:
            job = state["build_job"]
            if job and job.status == "running":
                job.cancel()
                job.wait(10)
                diagnostics.log(f"New job from {job.model_name} "
                                "cancelled")
            return self._redirect("/building")

        if parts == ["diagnostics", "clear"]:
            diagnostics.clear()
            return self._redirect("/diagnostics",
                                  msg="The diagnostics log is now empty.")

        if parts[0] != "project":
            return self._redirect("/")

        session = self._need_session()
        if not session:
            return

        # Remember which editor page this request's form lives on, so
        # every change staged below records where it came from - the
        # Review tab's Discard uses it to send the user back there.
        session.stage_source = self._stage_source(
            parts, field, settings_catalog.TABS)

        if parts[1] == "unit-answer":
            return self._post_unit_answer(session, field)

        if parts[1] == "setting" and len(parts) == 3:
            key = urllib.parse.unquote(parts[2])
            return self._post_setting(session, key, form, field)

        if parts[1] == "object" and len(parts) == 3:
            return self._post_object(session, parts[2], form, field)

        if parts[1] == "discard":
            return self._post_discard(session, form, field)

        if parts[1] == "reload":
            lines = session.reload()
            viewport.reset_cache(session)
            diagnostics.log(f"Reloaded {session.path.name} after an "
                            "outside change")
            return_to = field("return_to")
            if not return_to.startswith("/project/"):
                return_to = "/project/quality"
            return self._redirect(return_to, msg=" ".join(lines))

        if parts[1] == "remove-empty-plates":
            return_to = field("return_to")
            if not return_to.startswith("/project/"):
                return_to = "/project/placement"
            try:
                lines = session.remove_empty_plates()
            except ProjectError as e:
                return self._redirect(return_to, msg=f"Problem: {e}")
            viewport.reset_cache(session)
            diagnostics.log(f"Empty plates removed on "
                            f"{session.path.name}: " + " ".join(lines))
            return self._redirect(return_to, msg=" ".join(lines))

        if parts[1] == "place-unplaced":
            return_to = field("return_to")
            if not return_to.startswith("/project/"):
                return_to = "/project/placement"
            try:
                lines = session.place_unplaced_objects()
            except ProjectError as e:
                return self._redirect(return_to, msg=f"Problem: {e}")
            viewport.reset_cache(session)
            diagnostics.log(f"Objects put on their plates on "
                            f"{session.path.name}: " + " ".join(lines))
            return self._redirect(return_to, msg=" ".join(lines))

        if parts[1] == "backups":
            lines = session.restore_backup(field("backup"))
            diagnostics.log(f"Restore on {session.path.name}: "
                            + " ".join(lines))
            return self._redirect("/project/backups", msg=" ".join(lines))

        if parts[1] == "save":
            lines = session.save()
            diagnostics.log(f"Saved {session.path.name}: "
                            + " ".join(lines))
            config_store.remember_recent(config, session.path)
            # Land back on the page the user saved from, never elsewhere.
            return_to = field("return_to")
            if not return_to.startswith("/project/"):
                return_to = "/project/review"
            return self._redirect(return_to, msg=" ".join(lines))

        if parts[1] == "slice":
            return self._post_slice(session, config, field)

        if parts[1] == "slice-cancel":
            job = state["slice_job"]
            if job and job.status == "running":
                job.cancel()
                job.wait(5)
                diagnostics.log(f"Slice cancelled on {session.path.name}")
                return self._redirect("/project/slice-report",
                                      msg="Slicing cancelled.")
            return self._redirect("/project/slice",
                                  msg="Nothing is being sliced right now.")

        if parts[1] == "close":
            job, extra = state["slice_job"], ""
            if job and job.status == "running":
                job.cancel()
                job.wait(5)
                diagnostics.log(f"Slice cancelled on {session.path.name} "
                                "(project closed)")
                extra = " The running slice was cancelled."
            state["slice_job"] = None
            state["session"] = None
            return self._redirect("/", msg="Project closed." + extra)

        # Tab forms that stage settings.
        curated = {tab_id: entries for tab_id, _name, entries
                   in settings_catalog.TABS}
        if parts[1] in curated:
            return self._post_curated(session, parts[1], curated[parts[1]],
                                      form, field)
        if parts[1] == "filaments":
            return self._post_filaments(session, form, field)
        if parts[1] == "flushing":
            return self._post_flushing(session, form, field)
        if parts[1] == "presets":
            return self._post_presets(session, field)
        if parts[1] == "save-settings":
            return self._post_save_settings(session, config, field)
        if parts[1] == "use-settings":
            return self._post_use_settings(session, config, field)
        if parts[1] == "placement":
            return self._post_placement(session, form, field)
        if parts[1] == "layers":
            return self._post_layers(session, field)

        self._redirect("/project/quality")

    # ----------------------------------------------- POST sub-handlers

    def _post_setup(self, config, field):
        """Check and save where OrcaSlicer and the projects are."""
        projects_dir = field("projects_dir").strip().strip('"').strip("'")
        # Paths are the app's job to format: quotes stripped, desktop
        # shortcuts resolved, an empty field filled by detection.
        slicer_exe, exe_note = config_store.normalize_exe_path(
            field("slicer_exe"))
        if not slicer_exe:
            slicer_exe = orca_program.detect_exe() or ""
            if slicer_exe:
                exe_note = (f"Orca-Accessible-Wrapper found OrcaSlicer at "
                            f"{slicer_exe} by itself.")
        problems = []
        if projects_dir:
            try:
                Path(projects_dir).mkdir(parents=True, exist_ok=True)
            except OSError as e:
                problems.append(f"Could not create the projects folder: {e}")
        else:
            problems.append("The projects folder is required.")
        names = orca_program.EXE_NAMES
        if not slicer_exe or not Path(slicer_exe).is_file():
            problems.append("OrcaSlicer's program was not found at that "
                            "path. Leave the field empty to let "
                            "Orca-Accessible-Wrapper look in the standard "
                            "install places.")
        elif Path(slicer_exe).name.lower() not in [n.lower() for n in names]:
            detected = orca_program.detect_exe()
            problems.append(
                "That file is not OrcaSlicer's program - its program is "
                f"called {' or '.join(names)}."
                + (f" Orca-Accessible-Wrapper found it at {detected}; paste "
                   "that, or leave the field empty to use it."
                   if detected else ""))
        if problems:
            return self._redirect("/setup", msg=" ".join(problems))
        config.update(projects_dir=projects_dir, slicer_exe=slicer_exe)
        config_store.save(config)
        note = f" {exe_note}" if exe_note else ""
        # The first setup goes on to the printer, then to the tour
        # (skippable); later visits to Settings go straight home.
        if not config.get("printers"):
            return self._redirect("/printers", msg=(
                f"Saved.{note} Next, choose your printer."))
        return self._redirect(
            "/" if config.get("tour_seen") else "/tour?first=1",
            msg=f"Settings saved.{note}")

    # ----------------------------------------------------- Bambuddy

    def _post_bambuddy(self, config, field):
        """Save, test or remove Bambuddy's address and key. The key goes
        into no link and no page, so a problem is shown right here."""
        old_address, old_key = bambuddy.settings(config)
        if field("action") == "remove":
            config.pop("bambuddy", None)
            config_store.save(config)
            return self._redirect("/bambuddy", msg=(
                "Removed Bambuddy's address and API key from this program. "
                "The key still works until you delete it in Bambuddy."))
        typed = field("address")
        problems = {}
        address = key = ""
        try:
            address = bambuddy.clean_address(typed)
        except bambuddy.AddressProblem as e:
            problems["address_problem"] = str(e)
        try:
            key = bambuddy.clean_key(field("key"))
        except bambuddy.KeyProblem as e:
            problems["key_problem"] = str(e)
        if not problems and not key and old_key:
            if address == old_address:
                key = old_key
            else:
                # Whoever changes the address must not get the saved key
                # sent there.
                problems["key_problem"] = (
                    "The saved API key belongs to the old address, so it is "
                    "not sent to a new one. Paste the key again.")
        if problems:
            return self._send_html(webui.render_bambuddy(
                typed, bool(old_address), bool(old_key),
                msg="Nothing was saved. " + " ".join(problems.values()),
                **problems))
        config["bambuddy"] = {"address": address, "key": key}
        config_store.save(config)
        saved = f"Saved. Bambuddy's address is {address}."
        if field("action") != "test":
            return self._redirect("/bambuddy", msg=saved)
        try:
            result = "The test worked. " + bambuddy.test(address, key)
            diagnostics.log("The test of the connection to Bambuddy worked")
        except bambuddy.BambuddyError as e:
            result = f"The test did not work. {e}"
        return self._redirect("/bambuddy", msg=f"{saved} {result}")

    # ----------------------------------------------------- printers

    # A search through every manufacturer shows at most this many.
    MAX_MATCHES = 100

    def _get_printers(self, config):
        """Your printers, and the list to choose more from: one
        manufacturer's printers, a search's matches, or both combined."""
        exe = config.get("slicer_exe")
        maker = self._query().get("maker", [""])[0]
        search = self._query().get("q", [""])[0].strip()
        makers = orca_presets.makers(exe)
        own = orca_presets.list_user_presets("machine")
        if own:
            makers = [("user", "Printers you saved in OrcaSlicer",
                       len(own))] + makers
        found = None
        if maker or search:
            if maker == "user":
                found = own
            elif maker:
                found = orca_presets.printers(exe, maker)
            else:
                found = own + orca_presets.list_presets(exe, "machine")
            found = match_names(found, search)
        total = len(found or [])
        if found and not maker:
            found = found[:self.MAX_MATCHES]
        return self._send_html(webui.render_printers(
            config.get("printers", []), makers, maker, search, found, total,
            problem=orca_presets.library_problem(exe),
            first=not config.get("tour_seen"), msg=self._msg()))

    def _post_printers(self, config, field):
        name = field("printer")
        back = "/printers?" + urllib.parse.urlencode(
            {"maker": field("maker"), "q": field("q")})
        if field("action") == "remove":
            mine = config.get("printers", [])
            if name in mine:
                config["printers"] = [n for n in mine if n != name]
                config_store.save(config)
            return self._redirect("/printers", msg=(
                f"{name} is no longer in your printers. Projects saved for "
                "it are not touched."))
        if not name:
            return self._redirect(back, msg="Choose a printer first.")
        if not orca_presets.is_printer(config.get("slicer_exe"), name):
            return self._redirect(back, msg=(
                f"OrcaSlicer has no printer named {name}."))
        new = config_store.add_names(config, "printers", [name])
        return self._redirect("/printers", msg=(
            f"{name} was added to your printers." if new else
            f"{name} is already one of your printers."))

    def _open_project(self, path, config, note=""):
        # slicer_exe lets the session classify keys by scope and read the
        # slicer's preset library. Raises ProjectError with guidance.
        # note: prepended to the spoken open message (e.g. how a freshly
        # created project came to be).
        session = slicer_project.ProjectSession(
            path, slicer_exe=config.get("slicer_exe"))
        # A slice job (running or finished) belongs to the previous
        # project; never show its report against this one.
        job = state["slice_job"]
        if job and job.status == "running":
            job.cancel()
            job.wait(5)
            diagnostics.log("Slice cancelled (another project opened)")
        state["slice_job"] = None
        state["session"] = session
        config_store.remember_recent(config, session.path)
        # The project's printer and filaments join the user's own lists -
        # "what is loaded" without asking anyone.
        config_store.add_names(
            config, "printers",
            [session.settings.get("printer_settings_id", "")])
        config_store.add_names(
            config, "filaments",
            session.settings.get("filament_settings_id") or [])
        diagnostics.log(
            f"Opened {session.path.name} (written by "
            f"{session.application}, "
            f"{len(session.structure_notes)} structure note(s))")
        # Structure notes are spoken with the open message AND stay
        # visible on every editor page until the project is closed.
        notes = " ".join(session.structure_notes)
        return self._redirect(
            "/project/quality",
            msg=(f"{note} " if note else "")
                + f"Opened {session.path.name}. "
                + " ".join(session.summary())
                + (f" {notes}" if notes else ""))

    def _post_upload_project(self, config):
        """Server mode: keep an uploaded project in the projects folder,
        under a name of its own, and open it."""
        if self._server_names() is None or not self._uploaded_files():
            return self._redirect("/files", msg=(
                "Choose a project file to upload first."))
        sent = self._uploaded_files()[0].name
        job = state["build_job"]
        taken = ([job.target] if job and job.status == "running" else [])
        target = self._upload.move_project(config["projects_dir"], taken)
        renamed = (f" It is called {target.name} there, because there "
                   f"already was a project named {sent}."
                   if target.name != sent else "")
        before = state["session"]
        try:
            return self._open_project(str(target), config, note=(
                f"Uploaded {sent} to the projects folder on the server."
                f"{renamed} You are editing that copy; the file on your "
                "own computer stays as it is."))
        except Exception as e:
            # Not a project this program can open: do not keep it.
            if state["session"] is before:
                target.unlink(missing_ok=True)
            if not isinstance(e, ProjectError):
                raise
            return self._redirect("/files", msg=(
                f"Problem: {e} The uploaded file was not kept."))

    def _get_start(self, config):
        printers, exe = config.get("printers", []), config.get("slicer_exe")
        defaults, msg, saved = {}, self._msg(), []
        for printer in printers:
            try:
                process, filament = orca_presets.default_presets(exe, printer)
            except orca_presets.ProfileError:
                continue    # the build says what is wrong with the library
            if process and filament:
                defaults[printer] = webui.settings_words(
                    process, [filament], newjob.DEFAULT_BED_TYPE)
        try:
            saved = saved_settings.load()
        except ProjectError as e:
            msg = " ".join(filter(None, [msg, f"Problem: {e}"]))
        query = self._query()

        def typed(key):
            return query.get(key, [""])[0]
        return self._send_html(webui.render_start(
            printers, typed("printer") or config.get("last_printer", ""),
            msg=msg, name=typed("name"), model_path=typed("model_path"),
            name_problem=typed("name_problem"),
            server=self._server_names() is not None, saved=saved,
            defaults=defaults))

    def _save_settings_url(self, name):
        return "/project/save-settings?" + urllib.parse.urlencode(
            {"name": name})

    def _get_save_settings(self, session, msg):
        conflict = session.unit_conflict()
        if conflict:
            return self._redirect("/project/unit-question?"
                                  + urllib.parse.urlencode({
                                      "key": conflict["key"], "return_to":
                                      "/project/save-settings"}))
        name = self._query().get("name", [""])[0].strip()
        try:
            entry = saved_settings.capture(session)
            old = saved_settings.find(entry["printer"], name)
        except ProjectError as e:
            return self._redirect("/project/presets", msg=f"Problem: {e}")
        return self._send_html(webui.render_save_settings(
            session, entry, old["name"] if old else name,
            exists=old is not None, msg=msg))

    def _post_save_settings(self, session, config, field):
        name = " ".join(field("name").split())
        if session.unit_conflict():
            return self._redirect(self._save_settings_url(name))
        try:
            # Only the settings that the page named may be replaced.
            entry = saved_settings.save(
                session, name, replace=bool(name) and
                field("replace").casefold() == name.casefold())
        except ProjectError as e:
            return self._redirect(self._save_settings_url(name),
                                  msg=f"Not saved: {e}")
        config_store.add_names(config, "printers", [entry["printer"]])
        diagnostics.log(f"Settings of {session.path.name} saved as "
                        f"{entry['name']} for {entry['printer']}")
        return self._redirect("/project/presets", msg=(
            f"Saved the settings as {entry['name']}. The Start page offers "
            f"them for {entry['printer']}."))

    def _post_use_settings(self, session, config, field):
        back = "/project/presets"
        try:
            saved = saved_settings.by_id(field("saved"))
            if saved is None:
                return self._redirect(back, msg=(
                    "Those saved settings do not exist any more. Choose "
                    "again." if field("saved") else
                    "Choose saved settings first."))
            left_out = newjob.use_saved(session, config.get("slicer_exe"),
                                        saved)
        except ProjectError as e:
            return self._redirect(back, msg=f"Problem: {e}")
        n = len(session.pending)
        diagnostics.log(f"Saved settings {saved['name']} staged on "
                        f"{session.path.name}: {n} changes waiting"
                        + (f"; left out {', '.join(left_out)}"
                           if left_out else ""))
        note = ("" if not left_out else
                " These could not be used, because the project does not have "
                "them in this form: " + ", ".join(
                    map(settings_catalog.label_for, left_out)) + ".")
        if not n:
            return self._redirect(back, msg=(
                f"This project has the settings {saved['name']} already."
                + note))
        return self._redirect("/project/review", msg=(
            f"The saved settings {saved['name']} are ready to be used. "
            f"{n} change{'s are' if n != 1 else ' is'} waiting below; "
            "nothing is saved until you press Save all changes." + note))

    def _get_saved_settings(self, parts):
        msg = self._msg()
        try:
            saved = saved_settings.load()
        except ProjectError as e:
            return self._send_html(webui.render_saved_settings(
                [], msg=f"Problem: {e}"))
        if len(parts) == 1:
            return self._send_html(webui.render_saved_settings(saved, msg=msg))
        entry = next((e for e in saved if e["id"] == parts[1]), None)
        if entry is None:
            return self._redirect("/saved-settings", msg=(
                "Those saved settings do not exist any more."))
        return self._send_html(webui.render_saved_entry(entry, msg=msg))

    def _post_saved_settings(self, entry_id, field):
        try:
            if field("action") == "delete":
                entry = saved_settings.delete(entry_id)
                msg = (f"Deleted the saved settings {entry['name']}."
                       if entry else
                       "Those saved settings were deleted already.")
            else:
                old, entry = saved_settings.rename(entry_id, field("name"))
                msg = f"Renamed {old} to {entry['name']}."
        except ProjectError as e:
            return self._redirect(
                f"/saved-settings/{urllib.parse.quote(entry_id, safe='')}",
                msg=f"Problem: {e}")
        diagnostics.log(msg)
        return self._redirect("/saved-settings", msg=msg)

    def _start_form(self, field):
        """What the Start page is to show again if there is a problem.
        field: gives the text of a form field."""
        return {"name": field("project_name"), "printer": field("printer"),
                "model_path": field("model_path"),
                "files": "1" if self._upload is not None
                and self._upload.files else ""}

    def _to_start(self, typed, msg="", name_problem=""):
        """Back to the Start page with what was typed. A browser does not
        let a page fill in chosen files, so those are asked for again."""
        if typed["files"]:
            msg = " ".join(filter(None, [
                msg, "Choose the model files on this computer again."]))
        query = {k: v for k, v in typed.items() if v and k != "files"}
        if name_problem:
            query["name_problem"] = name_problem
            msg = " ".join(filter(None, [name_problem, msg]))
        return self._redirect(
            "/start" + ("?" + urllib.parse.urlencode(query) if query else ""),
            msg=msg)

    def _post_new_job(self, config, field):
        """Create a project from model files (see newjob.py): on
        OrcaSlicer's own presets for the chosen printer, or on settings the
        user saved for it."""
        printer, saved = field("printer"), None
        typed = self._start_form(field)
        if printer.startswith("saved:"):
            try:
                saved = saved_settings.by_id(printer.removeprefix("saved:"))
            except ProjectError as e:
                return self._to_start(typed, msg=f"Problem: {e}")
            if saved is None:
                return self._to_start(typed, msg=(
                    "Those saved settings do not exist any more. Choose "
                    "again."))
            printer = saved["printer"]
        models = list(self._uploaded_files())
        model = field("model_path").strip().strip('"')
        if not model and not models:
            return self._to_start(typed, msg=(
                "Choose a model file first, or type its full path."))
        if model:
            model_path = Path(model)
            if not model_path.is_file():
                return self._to_start(typed, msg=(
                    f"No file was found at {model}. Check the path - it "
                    "must include the folder and the file name."))
            if model_path.suffix.lower() not in newjob.MODEL_SUFFIXES:
                return self._to_start(typed, msg=(
                    f"{model_path.name} is not a model file "
                    "Orca-Accessible-Wrapper can start from. It takes STL, "
                    "STEP and OBJ files. A 3MF project opens directly from "
                    "the Open a project page instead."))
            models.append(model_path)
        if not printer:
            return self._to_start(typed, msg=(
                "Choose which printer this job is for first."))
        exe = config.get("slicer_exe")
        if not exe or not Path(exe).is_file():
            return self._to_start(typed, msg=(
                "The slicer program was not found at the configured "
                "path. Check it on the Settings page."))

        projects_dir = Path(config["projects_dir"])
        projects_dir.mkdir(parents=True, exist_ok=True)
        if self._build_running():
            return self._redirect("/building", msg=self._build_running())
        try:
            target = newjob.project_target(projects_dir, typed["name"])
        except newjob.NameProblem as e:
            return self._to_start(typed, name_problem=str(e))
        more = len(models) - 1
        name = models[0].name + (
            f" and {more} more file{'s' if more > 1 else ''}" if more else "")
        source = (f"the saved settings {saved['name']}" if saved
                  else "OrcaSlicer's own presets")
        upload = self._upload

        def build():
            try:
                return newjob.create_from_presets(exe, printer, models,
                                                  target, saved=saved)
            finally:
                if upload is not None:
                    upload.discard()

        diagnostics.log(f"New job {target.name} from {name} started for "
                        f"{printer} (settings from {source})")
        config["last_printer"] = printer
        config_store.save(config)
        job = build_job.BuildJob(build, target, name)
        self._upload = None     # the build deletes the files when it ends
        job.source, job.typed = source, typed
        state["build_job"] = job
        return self._redirect("/building")

    def _get_building(self, config):
        """The build's progress page while it runs; once it ends, the
        project opens (built) or the Start page says why (failed,
        cancelled). Reached again after that - a repeat of the
        page's last poll - it goes where the finished build went."""
        with state["lock"]:
            job = state["build_job"]
            if job is not None and job.status != "running":
                state["build_job"] = None
        if job is None:
            if state["session"]:
                return self._redirect("/project/quality")
            return self._redirect("/start")
        if job.status == "running":
            return self._send_html(webui.render_building(job,
                                                         msg=self._msg()))
        if job.status == "cancelled":
            return self._to_start(job.typed, msg=(
                f"Building the project {job.name} was "
                "cancelled. Nothing was kept."))
        if job.status == "failed":
            diagnostics.log(f"New job {job.target.name} failed: "
                            f"{job.error}")
            return self._to_start(job.typed, msg=f"Problem: {job.error}")
        diagnostics.log(f"New job: created {job.target.name} from "
                        f"{job.model_name} (settings from {job.source}) in "
                        f"{job.elapsed()} s")
        try:
            return self._open_project(str(job.target), config,
                                      note=" ".join(job.notes))
        except ProjectError as e:
            return self._redirect("/start", msg=f"Problem: {e}")

    def _post_curated(self, session, tab_id, entries, form, field):
        staged = 0
        present = set(form.get("__present", []))
        for key, _label, _help, _unit, control, _options in entries:
            if key not in session.settings:
                continue
            if control == "checkbox" and key in present:
                new = "1" if key in form else "0"
            else:
                if key not in form:
                    continue           # control was not on the page
                new = field(key)
            current = session.settings[key]
            if isinstance(current, list):
                # A curated scalar control over a list value edits every
                # slot to the same value only if the user changed it.
                if new != (current[0] if current else ""):
                    if session.stage_setting(key, [new] * len(current)):
                        staged += 1
            else:
                if session.stage_setting(key, new):
                    staged += 1
        note = ""
        if tab_id == "adhesion" and field("bed_type"):
            done, note = session.stage_bed_type(field("bed_type"))
            staged += int(bool(done))
            if not done:
                note = ""
        return self._staged_redirect(session, f"/project/{tab_id}", staged,
                                     note=note)

    def _staged_redirect(self, session, target, staged, note=""):
        """After staging: normal redirect, or the millimetres-or-percent
        question the moment a value needs it. Answering it (or fixing the
        value by hand) clears it."""
        msg = self._staged_msg(staged, session)
        unit = session.unit_conflict() if staged else None
        if unit:
            return self._redirect(
                "/project/unit-question?key="
                + urllib.parse.quote(unit["key"]) + "&return_to="
                + urllib.parse.quote(target), msg=msg)
        return self._redirect(target, msg=msg + (" " + note if note else ""))

    def _preset_view(self, session, config):
        """Options for the presets tab: everything OrcaSlicer offers for
        this printer as print profiles; for filaments and printers the
        user's own short lists, with the search fields adding matches
        from the full library on demand."""
        printer = (session.staged_preset("machine")
                   or session.settings.get("printer_settings_id", ""))
        full = orca_presets.preset_choices(config.get("slicer_exe"), printer)
        query = self._query()
        fil_search = query.get("filament_search", [""])[0].strip()
        mach_search = query.get("printer_search", [""])[0].strip()

        fil_opts = []
        current_fils = session.settings.get("filament_settings_id") or []
        fitting = set(full["filament"])
        for name in list(current_fils) + [
                n for n in config.get("filaments", []) if n in fitting]:
            if name and name not in fil_opts:
                fil_opts.append(name)

        mach_opts = []
        current_mach = session.settings.get("printer_settings_id", "")
        for name in [current_mach] + config.get("printers", []):
            if name and name not in mach_opts:
                mach_opts.append(name)

        try:
            saved = [e for e in saved_settings.load()
                     if e["printer"] == printer]
        except ProjectError:
            saved = []      # said where they are saved and on the Start page
        return {
            "saved": saved,
            "process": full["process"],
            "filament_options": fil_opts,
            "filament_matches": (match_names(full["filament"],
                                             fil_search)
                                 if fil_search else None),
            "filament_search": fil_search,
            "machine_options": mach_opts,
            "machine_matches": (match_names(full["machine"],
                                            mach_search)
                                if mach_search else None),
            "printer_search": mach_search,
        }

    def _post_presets(self, session, field):
        staged = 0
        config = config_store.load()
        process = field("process_preset")
        if process and session.stage_preset("process", process):
            staged += 1
        machine = field("machine_preset")
        if machine and session.stage_preset("machine", machine):
            staged += 1
            config_store.add_names(config, "printers", [machine])
        for i in range(session.filament_count()):
            name = field(f"filament_preset__{i}")
            if name and session.stage_preset("filament", name,
                                             filament_index=i):
                staged += 1
                config_store.add_names(config, "filaments", [name])
        # The which-filament-prints-each-object chooser also lives on
        # this tab (ext__<objectid>), same as on the Filaments tab.
        for o in session.objects():
            value = field(f"ext__{o['id']}")
            if value and session.stage_extruder(o["id"], value):
                staged += 1
        return self._staged_redirect(session, "/project/presets", staged)

    def _post_filaments(self, session, form, field):
        staged = 0
        # Per-filament settings arrive as key__i where i is the FILAMENT
        # index (0-based). The underlying list may hold one value per
        # filament or one block of k values per filament (H2C nozzle
        # variants); one field writes the filament's whole block, exactly
        # like the slicer GUI's single per-filament field.
        n = session.filament_count()
        list_edits = {}
        for name, values in form.items():
            if "__" not in name:
                continue
            base, _, idx = name.rpartition("__")
            if base in session.settings and idx.isdigit():
                list_edits.setdefault(base, {})[int(idx)] = values[0].strip()
        for key, by_index in list_edits.items():
            current = session.settings[key]
            if not isinstance(current, list) or n == 0 or len(current) % n:
                continue
            k = len(current) // n
            new = list(current)
            for i, v in by_index.items():
                # Only rewrite a filament's block when its field actually
                # changed from the value shown (the block's first entry);
                # an untouched field must never flatten per-variant values.
                if 0 <= i < n and v != current[i * k]:
                    new[i * k:(i + 1) * k] = [v] * k
            if session.stage_setting(key, new):
                staged += 1

        # The filament-to-nozzle maps: map__<i> on single-plate
        # projects, map__<plate>__<i> when there are several plates.
        plates = session.plates()
        multi_plate = len(plates) > 1
        for plate_entry in (plates or [{"id": None}]):
            pid = plate_entry["id"]
            _mode, fmap = session.filament_map(pid)
            if not fmap:
                continue
            prefix = f"map__{pid}__" if multi_plate else "map__"
            new_map = [field(f"{prefix}{i}", fmap[i])
                       for i in range(len(fmap))]
            if session.stage_filament_map(new_map, plate_id=pid):
                staged += 1

        # Per-object filament: ext__<objectid>.
        for o in session.objects():
            value = field(f"ext__{o['id']}")
            if value and session.stage_extruder(o["id"], value):
                staged += 1

        return self._redirect("/project/filaments",
                              msg=self._staged_msg(staged, session))

    def _post_flushing(self, session, form, field):
        """The flushing-and-prime-tower page: matrix, multiplier,
        waste destinations, prime tower fields - staged like any edit."""
        staged = 0
        n = session.filament_count()

        def numeric(name, value, allow_negative=False):
            try:
                v = float(value)
            except ValueError:
                raise ProjectError(
                    f"{name} needs a plain number; got {value!r}.")
            if v < 0 and not allow_negative:
                raise ProjectError(f"{name} cannot be negative.")
            return value.strip()

        # The matrix: fields flush__<extruder>_<from>_<to>, diagonal
        # untouched. Only rebuild when the page actually carried a grid.
        matrix = session.settings.get(session.catalog.FLUSH_MATRIX_KEY)
        grid_fields = {name: values[0] for name, values in form.items()
                       if name.startswith("flush__")}
        if (grid_fields and isinstance(matrix, list) and n
                and len(matrix) % (n * n) == 0):
            new = list(session.effective_setting(session.catalog.FLUSH_MATRIX_KEY))
            for name, value in grid_fields.items():
                try:
                    e, i, j = (int(p) for p in
                               name[len("flush__"):].split("_"))
                except ValueError:
                    continue
                pos = e * n * n + i * n + j
                if 0 <= pos < len(new) and i != j:
                    new[pos] = numeric(
                        f"Flush volume from filament {i + 1} to "
                        f"{j + 1}", value)
            if session.stage_setting(session.catalog.FLUSH_MATRIX_KEY, new):
                staged += 1

        multiplier = session.settings.get(session.catalog.FLUSH_MULTIPLIER_KEY)
        if isinstance(multiplier, list):
            new_mult = list(
                session.effective_setting(session.catalog.FLUSH_MULTIPLIER_KEY))
            changed = False
            for e in range(len(new_mult)):
                v = field(f"flushmult__{e}")
                if v and v != new_mult[e]:
                    new_mult[e] = numeric(f"Flush multiplier {e + 1}", v)
                    changed = True
            if changed and session.stage_setting(
                    session.catalog.FLUSH_MULTIPLIER_KEY, new_mult):
                staged += 1

        present = set(form.get("__present", []))
        for key, _label, _help in session.catalog.FLUSH_TOGGLES:
            if key in session.settings and key in present:
                new_v = "1" if key in form else "0"
                if session.stage_setting(key, new_v):
                    staged += 1

        for key, _label, _help, _unit, control, _options in session.catalog.PRIME_TOWER:
            if key not in session.settings:
                continue
            if control == "checkbox":
                if key not in present:
                    continue
                new_v = "1" if key in form else "0"
            else:
                new_v = field(key)
                if not new_v:
                    continue
                new_v = numeric(session.catalog.label_for(key), new_v,
                                allow_negative=True)
            current = session.settings[key]
            if isinstance(current, list):
                if new_v != (current[0] if current else ""):
                    if session.stage_setting(key, [new_v] * len(current)):
                        staged += 1
            elif session.stage_setting(key, new_v):
                staged += 1

        return self._redirect("/project/flushing",
                              msg=self._staged_msg(staged, session))

    def _post_placement(self, session, form, field):
        # The automatic commands are buttons: when one was pressed it
        # is the whole request - the position fields on the page are
        # ignored, so a half-typed number never sneaks into an
        # automatic result.
        if (field("arrange") or field("orient") or field("orient_plate")
                or field("lay")):
            return self._post_auto_placement(session, field)
        if (field("copy") or field("remove") or field("add_model")
                or field("arrange_spill")):
            return self._post_object_ops(session, field)
        staged = 0
        warning = ""
        plate = session.plate_size()
        centre_id = field("centre")
        plate_of = {oid: p["id"] for p in session.plates()
                    for oid in p["object_ids"]}
        for o in session.objects():
            # Fields hold PLATE-LOCAL coordinates; the file stores world
            # coordinates (plates tile in a grid), so convert here.
            origin = None
            pid = plate_of.get(o["id"])
            if pid is not None:
                origin = session.plate_origin(pid)
            ox, oy = origin if origin else (0.0, 0.0)
            # The fields show the model's REAL centre (its bounding
            # box's), which differs from the item translation the file
            # stores when the model's own origin is a corner (user
            # report 2026-11-14: Centre put a 176 mm tile's corner at
            # the plate centre). Translate in and out with the offset.
            (fw, fd), (cx_off, cy_off), readable = \
                session.object_footprint(o["id"])
            # The position as it WILL be: a staged tilt or stretch
            # keeps the centre by moving the item's anchor, so the
            # anchor comes from the effective placement, not the file.
            base_x, base_y = webui.placement_anchor(session, o)
            shown_x = f"{base_x - ox + cx_off:g}"
            shown_y = f"{base_y - oy + cy_off:g}"
            typed_x = (field(f"x__{o['id']}", shown_x) or "").strip()
            typed_y = (field(f"y__{o['id']}", shown_y) or "").strip()
            moving = True
            if centre_id == o["id"] and plate:
                lx = plate[0] / 2 - cx_off
                ly = plate[1] / 2 - cy_off
            elif typed_x == shown_x and typed_y == shown_y:
                # Untouched: whatever is staged stays as it is.
                moving = False
            else:
                try:
                    # An untouched field (the text the page showed)
                    # keeps the exact position - rounding in the shown
                    # text must never stage a hair's-breadth move.
                    lx = (base_x - ox if typed_x == shown_x
                          else float(typed_x) - cx_off)
                    ly = (base_y - oy if typed_y == shown_y
                          else float(typed_y) - cy_off)
                except ValueError:
                    raise ProjectError(
                        f"The position for {o['name']} must be numbers "
                        "in millimetres.")
            if moving and session.stage_move(o["id"], lx + ox, ly + oy):
                staged += 1
                if plate:
                    off = webui._off_plate_warning(
                        lx + cx_off, ly + cy_off, plate,
                        (fw, fd) if readable else None)
                    if off:
                        warning = (f" Warning: {o['name']} is now "
                                   "partly or wholly outside the "
                                   f"{plate[0]:g} by {plate[1]:g} mm "
                                   "plate.")
            # Move to another plate: the select's baseline is the
            # current plate, so an untouched chooser stages nothing.
            target = field(f"replate__{o['id']}")
            new_staged = any(c["kind"] == "replate_new"
                             and c["objectid"] == o["id"]
                             for c in session.pending)
            if target == "new":
                if not new_staged:
                    session.stage_new_plate(o["id"])
                    staged += 1
            elif target and pid is not None and (target != pid
                                                 or new_staged):
                if new_staged and target == pid:
                    # Back to the current plate: drop the staged move.
                    session.pending = [
                        c for c in session.pending
                        if not (c["kind"] == "replate_new"
                                and c["objectid"] == o["id"])]
                    staged += 1
                elif session.stage_replate(o["id"], target):
                    staged += 1
            # Rotation: a non-zero value means "turn it by this much".
            rot = field(f"rot__{o['id']}", "0") or "0"
            if session.stage_rotate(o["id"], rot):
                staged += 1
            # Tilts about the plate's X and Y axes, the same way.
            for axis in session.TILT_AXES:
                tilt = field(f"rot{axis}__{o['id']}", "0") or "0"
                if session.stage_tilt(o["id"], axis, tilt):
                    staged += 1
            # Size: only an actually edited field stages (string
            # comparison against what the page showed, so float noise
            # never re-stages an untouched object).
            size = field(f"scale__{o['id']}")
            base = field(f"basescale__{o['id']}")
            if size and size != base and session.stage_scale(o["id"], size):
                staged += 1
            staged += self._post_axis_sizes(session, o, field)
        return self._redirect("/project/placement",
                              msg=self._staged_msg(staged, session) + warning)

    def _get_layers(self, session, msg):
        """The Pauses and filament changes tab: with ?plate=&height=
        a checked height's description (nothing staged), with
        ?openings=<plate> the heights where an opening gets covered."""
        query = self._query()

        def q(name):
            return query.get(name, [""])[0].strip()

        check = openings = None
        plates = {p["id"] for p in session.plates()}
        if q("plate") in plates and q("height"):
            check = {"plate": q("plate"), "height": q("height"),
                     "what": q("what"), "filament": q("filament")}
            try:
                check["lines"] = self._describe_height(
                    session, check)
            except ProjectError as e:
                msg = f"Problem: {e}"
        if q("openings") in plates:
            openings = {"plate": q("openings"),
                        "found": session.covered_heights(
                            q("openings"))}
            n = len(openings["found"])
            msg = msg or (
                f"Plate {q('openings')}: {n} height"
                f"{'s' if n != 1 else ''} found where an opening "
                "gets covered." if n else
                f"Plate {q('openings')}: no opening gets covered.")
        return self._send_html(webui.render_layers_tab(
            session, check=check, openings=openings, msg=msg))

    @staticmethod
    def _describe_height(session, check):
        """What an event after check["height"] would do - staged on a
        throwaway copy of the pending list, so nothing stays staged."""
        saved = list(session.pending)
        try:
            return session.stage_layer_event(
                check["plate"], check["what"] or "pause",
                check["height"], check.get("filament") or None)
        finally:
            session.pending = saved

    def _post_layers(self, session, field):
        plate = field("plate")
        target = "/project/layers"
        if field("remove"):
            try:
                title = session.stage_layer_event_removal(
                    plate, field("remove"))
            except ProjectError as e:
                return self._redirect(target, msg=f"Problem: {e}")
            return self._redirect(target, msg=(
                f"Plate {plate}: {title} taken away. "
                + self._staged_msg(1, session)
                if session.pending else
                f"Plate {plate}: {title} taken away; nothing is waiting."))
        what = field("what", "pause")
        height = field("height").replace(",", ".")
        filament = field("filament") if what == "change" else None
        if field("check"):
            query = urllib.parse.urlencode(
                {"plate": plate, "what": what, "height": height,
                 "filament": filament or ""})
            return self._redirect(f"{target}?{query}#check-{plate}")
        try:
            lines = session.stage_layer_event(plate, what, height,
                                              filament)
        except ProjectError as e:
            query = urllib.parse.urlencode(
                {"plate": plate, "what": what, "height": height,
                 "filament": filament or ""})
            return self._redirect(f"{target}?{query}",
                                  msg=f"Problem: {e}")
        return self._redirect(target, msg=(
            f"Added on plate {plate}, not saved yet. " + " ".join(lines)
            + " " + self._staged_msg(1, session)))

    @staticmethod
    def _post_axis_sizes(session, o, field):
        """The width, depth and height fields of one object: each takes
        millimetres or a percentage of its shown size ("150%"). With
        "keep proportions" ticked, one changed size scales the whole
        object instead. Returns how many changes were staged."""
        oid = o["id"]
        targets = []
        for axis in "xyz":
            typed = (field(f"size{axis}__{oid}") or "").strip()
            shown = (field(f"basesize{axis}__{oid}") or "").strip()
            if not typed or typed == shown:
                targets.append(None)
                continue
            try:
                shown_mm = float(shown)
                if typed.endswith("%"):
                    target = shown_mm * float(typed[:-1].strip()) / 100.0
                else:
                    target = float(typed.replace("mm", "").strip())
            except ValueError:
                raise ProjectError(
                    f"The {axis.upper()} size of {o['name']} must be a "
                    "number of millimetres, or a percentage such as "
                    "150%.")
            targets.append((target, shown_mm))
        changed = [(i, t) for i, t in enumerate(targets) if t is not None]
        if not changed:
            return 0
        if field(f"keepprop__{oid}"):
            if len(changed) > 1:
                raise ProjectError(
                    f"With keep proportions ticked, change only one of "
                    f"the sizes of {o['name']} - the others follow.")
            _i, (target, shown_mm) = changed[0]
            if target <= 0 or shown_mm <= 0:
                raise ProjectError(
                    f"The size of {o['name']} must be more than 0 mm.")
            facts = session.object_transform_facts(oid)
            staged_scale = next((c for c in session.pending
                                 if c["kind"] == "scale"
                                 and c["objectid"] == oid), None)
            now = (float(str(staged_scale["new"]).rstrip("%"))
                   if staged_scale else
                   facts["scale_percent"] if facts else None)
            if not now:
                raise ProjectError(
                    f"The current size of {o['name']} could not be "
                    "read, so it cannot be scaled here.")
            return int(bool(session.stage_scale(
                oid, now * target / shown_mm)))
        return int(bool(session.stage_stretch(
            oid, tuple(t[0] if t else None for t in targets))))

    def _post_object_ops(self, session, field):
        """Copies, removal, adding a model file, and the arrange that
        spills onto new plates - all staged, all reviewable."""
        names = {o["id"]: o["name"] for o in session.objects()}
        try:
            if field("copy"):
                oid = field("copy")
                count, notes = session.stage_copy(
                    oid, field(f"copies__{oid}", "1") or "1")
                plural = "copies" if count != 1 else "copy"
                msg = (f"Staged {count} {plural} of "
                       f"{names.get(oid, 'the object')}, laid out with "
                       "the rest of the plate. They appear as objects "
                       "after you save." + "".join(" " + n for n in notes))
            elif field("remove"):
                oid = field("remove")
                if session.stage_remove(oid):
                    msg = (f"Staged: {names.get(oid, 'the object')} will "
                           "be removed when you save - any other staged "
                           "change to it was dropped. Discard on Review "
                           "changes to keep it.")
                else:
                    msg = (f"{names.get(oid, 'The object')} is already "
                           "staged for removal.")
            elif field("add_model"):
                pid = field("add_model")
                path = field(f"addmodel__{pid}", "")
                models = self._uploaded_files() + (
                    [path] if path.strip() else [])
                if not models:
                    raise ProjectError("Choose a model file first, or type "
                                       "its full path.")
                config = config_store.load()
                added, notes = session.stage_add_model(
                    models, config.get("slicer_exe"),
                    None if pid == "all" else pid)
                msg = ("Staged: " + ", ".join(added) + " will be added "
                       "and laid out with the rest of the plate when "
                       "you save." + "".join(" " + n for n in notes))
            else:
                pid = field("arrange_spill")
                staged, notes = session.stage_arrange_spill(
                    None if pid == "all" else pid)
                msg = (f"Staged a spot for {staged} object(s); what did "
                       "not fit goes onto new plates when you save."
                       + "".join(" " + n for n in notes))
        except ProjectError as e:
            msg = f"Nothing staged: {e}"
        return self._redirect("/project/placement", msg=msg)

    def _post_auto_placement(self, session, field):
        """The Placement tab's automatic commands: arrange one plate,
        or auto-orient one object or a whole plate. Every result is
        staged, never written - the same review-then-save flow as any
        other change."""
        names = {o["id"]: o["name"] for o in session.objects()}
        try:
            if field("arrange"):
                pid = field("arrange")
                staged, notes = session.stage_arrange(
                    None if pid == "all" else pid)
                msg = (f"Staged a fresh spot for {staged} object(s), at "
                       f"least {geometry.ARRANGE_GAP_MM:g} mm apart, "
                       "centred on the plate."
                       if staged else
                       "Everything already sits where arranging would "
                       "put it - nothing staged.")
                msg += "".join(" " + n for n in notes)
            elif field("lay"):
                oid = field("lay")
                name = names.get(oid, f"object {oid}")
                side = field(f"lay_side__{oid}", "largest") or "largest"
                if side not in session.LAY_SIDES:
                    side = "largest"
                words = session.SIDE_RESULT[side]
                if session.stage_orient(oid, side=side):
                    if session.orient_is_drop(oid):
                        msg = (f"{name} already lies that way, but was "
                               "off the plate - staged setting it down "
                               "onto the plate.")
                    else:
                        msg = (f"Staged: {name} will be turned with its "
                               f"{words} facing the plate, resting on "
                               "it in the same spot.")
                else:
                    msg = (f"{name} already lies that way - nothing to "
                           "change.")
            elif field("orient"):
                oid = field("orient")
                name = names.get(oid, f"object {oid}")
                if session.stage_orient(oid):
                    if session.orient_is_drop(oid):
                        msg = (f"Staged: {name} already lies well but "
                               "was off the plate - it will be set "
                               "down onto the plate.")
                    else:
                        msg = (f"Staged: {name} will be turned so its "
                               "most printable side lies on the plate.")
                else:
                    msg = (f"{name} already lies with its most "
                           "printable side down - nothing to change.")
            else:
                pid = field("orient_plate")
                members = next(
                    (p["object_ids"] for p in session.plates()
                     if p["id"] == pid), None)
                ids = ([oid for oid in names if oid in members]
                       if members else list(names))
                turned, dropped, fine, problems = [], [], [], []
                for oid in ids:
                    try:
                        if not session.stage_orient(oid):
                            fine.append(names[oid])
                        elif session.orient_is_drop(oid):
                            dropped.append(names[oid])
                        else:
                            turned.append(names[oid])
                    except ProjectError as e:
                        problems.append(str(e))
                bits = []
                if turned:
                    bits.append("Staged a better lying direction for "
                                + ", ".join(turned) + ".")
                if dropped:
                    bits.append("Staged setting " + ", ".join(dropped)
                                + " down onto the plate (the lie was "
                                "fine, the height was not).")
                if fine:
                    bits.append(", ".join(fine)
                                + (" already lie" if len(fine) > 1
                                   else " already lies")
                                + " well - nothing to change.")
                bits.extend(problems)
                msg = " ".join(bits) or "There is nothing on this plate."
            if session.pending:
                msg += (f" {len(session.pending)} change(s) waiting in "
                        "total - review and save to apply.")
        except ProjectError as e:
            msg = f"Problem: {e}"
        return self._redirect("/project/placement", msg=msg)

    def _post_object(self, session, objectid, form, field):
        """Stage per-object overrides from the object settings page.

        Fields arrive as obj__<key> with base__obj__<key> carrying the
        value that was shown, so only actual edits stage. Companion
        keys (skin/skeleton infill with sparse density) are staged
        alongside, exactly as Studio's own GUI writes them.
        """
        OBJECT_COMPANION_KEYS = session.catalog.OBJECT_COMPANION_KEYS
        label_for = session.catalog.label_for
        if objectid not in {o["id"] for o in session.objects()}:
            return self._redirect("/project/placement",
                                  msg=f"No object with id {objectid}.")
        target = f"/project/object/{objectid}"

        remove = field("remove")
        if remove:
            removed = session.stage_object_setting(objectid, remove, None)
            companions = [
                comp for comp in OBJECT_COMPANION_KEYS.get(remove, ())
                if session.stage_object_setting(objectid, comp, None)]
            if not removed:
                return self._redirect(target, msg=(
                    "That override is not set - nothing to remove."))
            note = (" Its companion values were removed with it."
                    if companions else "")
            total = len(session.pending)
            return self._redirect(target, msg=(
                f"Removal of the {label_for(remove)} override staged."
                f"{note} {total} change(s) waiting - review and save "
                "when ready."))

        present = set(form.get("__present", []))
        keys = {n[len("obj__"):] for n in form if n.startswith("obj__")}
        keys |= {n[len("obj__"):] for n in present
                 if n.startswith("obj__")}
        staged = 0
        for key in sorted(keys):
            marker = f"obj__{key}"
            baseline = field(f"base__{marker}")
            if marker in present:
                new = "1" if marker in form else "0"
            elif marker in form:
                new = field(marker)
            else:
                continue
            if new == baseline:
                continue
            if session.stage_object_setting(objectid, key, new):
                staged += 1
                for comp in OBJECT_COMPANION_KEYS.get(key, ()):
                    if (comp in session.settings
                            and session.stage_object_setting(
                                objectid, comp, new)):
                        staged += 1
        return self._staged_redirect(session, target, staged)

    def _post_unit_answer(self, session, field):
        """Studio's mm-or-% dialog answers.

        Yes - the number was a percentage: % is appended to the staged
        value. No - it was millimetres: the value stays as typed. Either
        way the change is marked confirmed so it is not asked again.
        """
        return_to = field("return_to", "/project/quality")
        if not return_to.startswith("/project/"):
            return_to = "/project/quality"
        key = field("key")
        new = session.answer_unit(key, field("answer") == "yes")
        if new is None:
            return self._redirect(return_to, msg=(
                "That change is no longer staged - nothing to clear up."))
        total = len(session.pending)
        return self._redirect(return_to, msg=(
            f"{key} staged as {new}. {total} change(s) waiting - review "
            "and save when ready."))

    def _post_setting(self, session, key, form, field):
        if key not in session.settings:
            return self._redirect("/project/all",
                                  msg=f"No setting named {key}.")
        current = session.settings[key]
        present = set(form.get("__present", []))

        def sent(name, default=""):
            # Only a checkbox sends the marker; unticked, it sends no value.
            if name in present:
                return "1" if name in form else "0"
            return field(name, default)

        if isinstance(current, list):
            new = [sent(f"{key}__{i}", value)
                   for i, value in enumerate(current)]
        else:
            new = sent(key)
        changed = session.stage_setting(key, new)
        if changed:
            return self._staged_redirect(
                session, f"/project/setting/{urllib.parse.quote(key)}", 1)
        msg = f"{key} is unchanged."
        return self._redirect(f"/project/setting/{urllib.parse.quote(key)}",
                              msg=msg)

    @staticmethod
    def _stage_source(parts, field, tabs):
        """The editor page a staging POST's form lives on, or None.

        Stamped onto each staged change (via session.stage_source) so
        the Review tab's Discard can land back on that page instead of
        leaving the user stranded on Review (Edis, 2026-08-31).
        """
        if parts[1] == "unit-answer":
            rt = field("return_to")
            return rt if rt.startswith("/project/") else None
        if parts[1] in ("setting", "object") and len(parts) == 3:
            return f"/project/{parts[1]}/{parts[2]}"
        if parts[1] == "use-settings":
            return "/project/presets"
        pages = {tab_id for tab_id, _name, _entries in tabs}
        pages |= {"filaments", "flushing", "presets", "placement",
                  "layers"}
        if parts[1] in pages:
            return f"/project/{parts[1]}"
        return None

    def _post_discard(self, session, form, field):
        """The Review tab's discard controls: one change (landing back
        on the page it was staged from), the ticked ones, or all."""
        if field("all"):
            labels = session.discard_many(range(len(session.pending)))
            if not labels:
                return self._redirect(
                    "/project/review",
                    msg="Nothing is staged - nothing to discard.")
            n = len(labels)
            return self._redirect("/project/review", msg=(
                f"All {n} staged change{'s' if n != 1 else ''} "
                "discarded: " + "; ".join(labels)
                + ". Nothing is waiting now."))
        if field("selected"):
            indexes = []
            for v in form.get("drop", []):
                try:
                    indexes.append(int(v))
                except ValueError:
                    pass
            labels = session.discard_many(indexes)
            if not labels:
                return self._redirect("/project/review", msg=(
                    "No change was ticked. Tick the changes to drop, "
                    "then press the button again - or use Discard all."))
            left = len(session.pending)
            return self._redirect("/project/review", msg=(
                f"Discarded {len(labels)}: " + "; ".join(labels) + ". "
                + (f"{left} change(s) still staged."
                   if left else "Nothing is waiting now.")))
        try:
            index = int(field("index", "-1"))
        except ValueError:
            index = -1
        change = session.discard_pending(index)
        if change is None:
            return self._redirect("/project/review",
                                  msg="That change is no longer staged.")
        target = change.get("source") or ""
        if not target.startswith("/project/"):
            return self._redirect(
                "/project/review", msg=f"Discarded: {change['label']}.")
        # Name the landing page when it is a plain tab; other pages
        # (a single setting, one object) describe themselves.
        tab_names = dict(webui.EDITOR_TABS)
        tab_names["flushing"] = "Flushing and prime tower"
        name = tab_names.get(target[len("/project/"):])
        where = (f"You are back on the {name} tab."
                 if name else "You are back on the page it came from.")
        return self._redirect(
            target, msg=f"Discarded: {change['label']}. {where}")

    @staticmethod
    def _sliced_plates(job):
        """The plate numbers with G-code in a finished job's file."""
        out = job.output_file() if job.status == "done" else None
        if not out:
            return []
        try:
            return toolpath.plates_in_output(out)
        except (OSError, zipfile.BadZipFile):
            return []

    def _send_sliced(self, session, whole=False):
        """The finished slice as a download: one plate's plain G-code,
        or (whole) the file exactly as the engine wrote it. Streamed -
        G-code runs to hundreds of megabytes."""
        job = state["slice_job"]
        out = (job.output_file()
               if job is not None and job.status == "done" else None)
        if not out:
            return self._redirect("/project/slice", msg=(
                "There is no sliced file yet - slice first."))
        stem = session.path.name
        if stem.lower().endswith(".3mf"):
            stem = stem[:-len(".3mf")]
        if job.plate:
            stem += f"-plate-{job.plate}"
        if whole or out.suffix.lower() != ".3mf":
            ending = (".gcode.3mf" if out.suffix.lower() == ".3mf"
                      else out.suffix)
            with open(out, "rb") as source:
                return self._send_download(source, out.stat().st_size,
                                           stem + ending)
        plates = self._sliced_plates(job)
        plate = self._query().get("plate", plates[:1])[0] if plates else ""
        if plate not in plates:
            return self._redirect("/project/slice-report", msg=(
                "The sliced file holds no G-code for that plate."))
        if len(plates) > 1:
            stem += f"-plate-{plate}"
        with zipfile.ZipFile(out) as z:
            member = z.getinfo(f"Metadata/plate_{plate}.gcode")
            with z.open(member) as source:
                return self._send_download(source, member.file_size,
                                           stem + ".gcode")

    # ------------------------------------------ sending to Bambuddy

    @staticmethod
    def _why_not_send(session, job):
        """Why the sliced file must not be printed, or ""."""
        if job is None or job.status != "done" or not job.output_file():
            return "There is no sliced file yet. Slice the project first."
        if job.project_path != session.path or job.project_changed():
            return ("The project was saved after it was sliced, so the "
                    "sliced file is out of date. Slice it again, then send "
                    "it.")
        return ""

    def _get_send(self, session, config, msg):
        """Everything about the print before it is sent. What the page
        says is kept under a one-time number that its form sends back."""
        address, key = bambuddy.settings(config)
        if not address:
            return self._redirect("/bambuddy", msg=(
                "Enter Bambuddy's address first."))
        job = state["slice_job"]
        problem = self._why_not_send(session, job)
        if problem:
            return self._send_html(webui.render_send_problem(
                session, problem, slice_again=True))
        plates = self._sliced_plates(job)
        number = self._query().get("plate", plates[:1])[0] if plates else ""
        if number not in plates:
            return self._redirect("/project/slice-report", msg=(
                "The sliced file holds no G-code for that plate."))
        plate = send_print.read_plate(job.output_file(), number)
        # A plate sliced alone is plate 1 of its file.
        plate["shown"] = job.plate or plate["plate"]
        again = f"/project/bambuddy?plate={number}"
        wanted = self._query().get("printer", [""])[0]
        try:
            printers = bambuddy.printers(address, key)
            fitting = send_print.fitting_printers(printers, plate["model"])
            if not fitting:
                return self._send_html(webui.render_send_problem(
                    session, self._no_such_printer(plate, printers),
                    slice_again=True))
            chosen = [p for p in fitting if str(p["id"]) == wanted]
            if not chosen and len(fitting) > 1:
                return self._send_html(webui.render_send_printers(
                    session, number, fitting, msg=msg))
            printer = (chosen or fitting)[0]
            again += f"&printer={printer['id']}"
            status = bambuddy.status(address, key, printer["id"])
        except bambuddy.BambuddyError as e:
            return self._send_html(webui.render_send_problem(
                session, str(e), again=again))
        problem = ""
        if printer["nozzle_count"] > 1:
            problem = ("Printers with two nozzles cannot be used from here "
                       "yet. Download the .gcode.3mf file and add it in "
                       "Bambuddy.")
        elif not status.get("connected"):
            problem = (f"Bambuddy has no connection to {printer['name']}, so "
                       "it cannot say what is loaded. Switch the printer on "
                       "and check again.")
        if problem:
            return self._send_html(webui.render_send_problem(
                session, problem, again=again))
        places = send_print.slots(status)
        name = send_print.upload_name(
            send_print.file_stem(session.path, job.plate))
        token = secrets.token_urlsafe(16)
        send = {"lock": threading.Lock(), "outcome": None, "job": job,
                "plate": plate, "printer": printer, "places": places,
                "status": status, "name": name, "again": again}
        sends = state["sends"]
        sends[token] = send
        for old in list(sends)[:-10]:
            sends.pop(old, None)
        return self._send_html(webui.render_send(
            session, token, send,
            send_print.suggest(plate["filaments"], places), msg=msg))

    @staticmethod
    def _no_such_printer(plate, printers):
        model = plate["model"] or "an unknown printer"
        if not printers:
            return "Bambuddy has no printer that can be used here."
        listed = ", ".join(
            p["name"] + (f" ({p['model']})" if p["model"] else
                         " (no model set in Bambuddy)") for p in printers)
        return (f"This file was sliced for {model}, and Bambuddy has no such "
                f"printer. It has: {listed}. Choose the right printer on the "
                "Printer and presets tab, save and slice again.")

    def _post_send(self):
        """Send what the page described. The same page sends only once,
        however often its buttons are pressed."""
        form = self._form()
        session = self._need_session()
        if session is None:
            return
        send = state["sends"].get(form.get("token", [""])[0])
        if send is None:
            return self._redirect("/project/slice-report", msg=(
                "Nothing was sent, because that page was out of date. "
                "Choose Send to Bambuddy again."))
        with send["lock"]:   # a second press waits for the first
            if send["outcome"]:
                return self._redirect("/project/slice-report", msg=(
                    "Nothing was sent a second time. The first time: "
                    + send["outcome"]))
            problem = self._why_not_send(session, send["job"])
            if state["slice_job"] is not send["job"]:
                problem = problem or ("The project was sliced again since. "
                                      "Choose Send to Bambuddy again.")
            if problem:
                return self._redirect("/project/slice-report",
                                      msg=f"Nothing was sent. {problem}")
            ids = {str(p["id"]): p["id"] for p in send["places"]}
            chosen, missing = {}, []
            for f in send["plate"]["filaments"]:
                answer = form.get(f"filament-{f['slot']}", [""])[0]
                if answer in ids:
                    chosen[f["slot"]] = ids[answer]
                else:
                    missing.append(f["slot"])
            if missing:
                return self._send_html(webui.render_send(
                    session, form["token"][0], send, chosen, missing=missing,
                    msg="Nothing was sent. Choose where each filament comes "
                        "from."))
            wait = form.get("action", [""])[0] != "print"
            address, key = bambuddy.settings(config_store.load())
            if not address:
                return self._redirect("/bambuddy", msg=(
                    "Nothing was sent. Enter Bambuddy's address first."))
            send["outcome"] = self._send_now(address, key, send, chosen, wait)
        self._redirect("/project/slice-report", msg=send["outcome"])

    @staticmethod
    def _send_now(address, key, send, chosen, wait):
        """Upload and queue; what came of it, in words."""
        name, printer = send["name"], send["printer"]["name"]
        try:
            file_id = bambuddy.upload(address, key,
                                      send["job"].output_file(), name)
        except (bambuddy.Refused, bambuddy.NotReached) as e:
            return f"Nothing was sent. {e}"
        except bambuddy.BambuddyError as e:
            return (f"The file may not have arrived. {e} Nothing was put in "
                    "the queue, so nothing will print.")
        outside = {p["id"] for p in send["places"] if p["external"]}
        try:
            waits = bambuddy.queue(
                address, key, file_id, send["printer"]["id"],
                send["plate"]["plate"], send_print.ams_mapping(chosen),
                not set(chosen.values()) <= outside, wait)
        except (bambuddy.Refused, bambuddy.NotReached) as e:
            return (f"{name} is in Bambuddy's library, but not in the queue, "
                    f"so it will not print. {e}")
        except bambuddy.BambuddyError as e:
            return (f"{name} is in Bambuddy's library. Whether it is also in "
                    f"the queue is not known. {e} Look at the queue in "
                    "Bambuddy before you send it again, or it may print "
                    "twice.")
        diagnostics.log(f"Sent {name} to Bambuddy's queue ("
                        + ("waits to be started" if waits else
                           "starts when the printer is ready") + ")")
        done = f"{name} is in Bambuddy's queue for {printer}."
        if not waits:
            return (f"{done} Bambuddy starts it when the printer is ready. "
                    "If it does not start, the queue in Bambuddy says why.")
        if wait:
            return f"{done} It waits until you start it in Bambuddy."
        return (f"{done} It does not start by itself: Bambuddy is set to "
                "wait until someone starts it there.")

    def _send_download(self, source, size, name):
        """A file for the browser to save under the given name."""
        plain = "".join(c if c.isascii() and c.isprintable()
                        and c not in '"\\' else "_" for c in name)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition",
                         f'attachment; filename="{plain}"; filename*='
                         f"UTF-8''{urllib.parse.quote(name, safe='')}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        shutil.copyfileobj(source, self.wfile, 1024 * 1024)

    def _preview_target(self):
        """(sliced file, plates in it, chosen plate) for the newest
        finished slice, or None when there is nothing to preview."""
        job = state["slice_job"]
        if job is None or job.status != "done":
            return None
        out = job.output_file()
        if not out:
            return None
        try:
            plates = toolpath.plates_in_output(out)
        except Exception:
            plates = []
        if not plates:
            return None
        wanted = self._query().get("plate", [""])[0]
        if wanted not in plates:
            wanted = str(job.plate) if str(job.plate) in plates else plates[0]
        return out, plates, wanted

    def _preview_entry(self, config):
        target = self._preview_target()
        if target is None:
            return None
        out, _plates, plate = target
        session = state["session"]
        size = session.plate_size() if session else None
        return state["preview"].ensure(out, plate, size)

    def _preview_page(self, session, config, msg):
        """The sliced preview (Phase V): the layer facts in words, and
        the toolpath picture as their mirror. Needs a finished slice;
        the parse runs once in the background and the page refreshes
        itself until it is ready."""
        target = self._preview_target()
        if target is None:
            return self._redirect("/project/slice", msg=(
                "Slice the project first - the preview reads the "
                "sliced file."))
        out, plates, plate = target
        entry = state["preview"].ensure(out, plate, session.plate_size())
        layer = self._query().get("layer", [""])[0]
        return self._send_html(webui.render_preview(
            session, entry, plates, layer_query=layer, msg=msg,
            sliced_name=out.name))

    def _post_slice(self, session, config, field):
        """Start a headless slice of the SAVED project file.

        Runs only from the user pressing "Slice now" (the
        never-act-uninvited rule holds); refuses with guidance while
        unsaved changes or an outside edit make the file's contents
        uncertain.
        """
        if session.pending:
            return self._redirect("/project/slice")
        if session.is_stale():
            return self._redirect("/project/quality", msg=(
                "The project file changed on disk after Orca-Accessible-Wrapper "
                "read it - probably saved from OrcaSlicer. Reload "
                "the file from disk (the warning on this page has the "
                "button) and check the settings before slicing."))
        job = state["slice_job"]
        if job and job.status == "running":
            return self._redirect("/project/slicing",
                                  msg="Slicing is already running.")
        exe = config.get("slicer_exe")
        if not exe or not Path(exe).is_file():
            raise ProjectError(
                "The slicer program was not found at the configured "
                "path. Check it on the Settings page.")
        plate = field("plate", "0")
        if not plate.isdigit():
            plate = "0"

        # Read now: the outcome is logged on the slicer's thread.
        printer = (getattr(session, "settings", None) or {}).get(
            "printer_settings_id", "")

        def log_outcome(finished):
            e = finished.elapsed()
            if finished.status == "done":
                r = finished.report
                diagnostics.log(
                    f"Slice finished on {session.path.name} in {e} s: "
                    f"{orca_engine.friendly_duration(r['total_time_s'])}"
                    f" print time, {r['total_grams']:.1f} g, "
                    f"{len(r['warnings'])} warning(s)")
            elif finished.status != "cancelled":
                problem = (finished.report or {}).get("error_string") \
                    or (finished.report or {}).get("problem") or ""
                diagnostics.log(
                    f"Slice {finished.status} on {session.path.name} "
                    f"after {e} s: {problem}")

        # One plate of several: the engine slices a copy holding that
        # plate alone, so the printable file holds no other plate.
        single = {}
        if plate != "0" and len(session.plates()) > 1:
            folder = Path(tempfile.mkdtemp(prefix="orca-accessible-wrapper-plate-"))
            try:
                single = {"engine_input": slicer_project.one_plate_copy(
                              session.path, plate,
                              folder / session.path.name),
                          "engine_plate": 1}
            except ProjectError as e:
                shutil.rmtree(folder, ignore_errors=True)
                if "nothing on it" in str(e):
                    raise
                diagnostics.log(f"One-plate copy not made ({e}); "
                                "slicing the whole project's plate")

        state["preview"].reset()
        state["slice_job"] = orca_engine.SliceJob(
            exe, session.path, plate=int(plate), on_finish=log_outcome,
            **single)
        what = "all plates" if plate == "0" else f"plate {plate}"
        diagnostics.log(f"Slice started on {session.path.name} ({what}"
                        + (", as a one-plate copy" if single else "")
                        + ")")
        return self._redirect("/project/slicing")

    @staticmethod
    def _staged_msg(staged, session):
        total = len(session.pending)
        if staged == 0:
            return ("Nothing changed on this tab. "
                    + (f"{total} change(s) still staged." if total else ""))
        return (f"{staged} change(s) staged. {total} in total waiting - "
                "review and save when ready.")

    # -------------------------------------------------------- helpers

    def _serve_static(self, name):
        target = (STATIC_DIR / name).resolve()
        if not str(target).startswith(str(STATIC_DIR)) or not target.is_file():
            self._redirect("/")
            return
        types = {".css": "text/css", ".js": "text/javascript"}
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type",
                         types.get(target.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    @staticmethod
    def _recent_entries(config):
        """Recent projects as (path, display line) with live details."""
        entries = []
        for raw in config.get("recent", []):
            p = Path(raw)
            if not p.is_file():
                continue
            when = datetime.datetime.fromtimestamp(p.stat().st_mtime)
            entries.append(
                (raw, f"{p.name} - last saved {when:%Y-%m-%d %H:%M}"))
        return entries

    @staticmethod
    def _folder_entries(config):
        """3MFs in the projects folder as (path, display), newest first."""
        folder = Path(config.get("projects_dir", ""))
        entries = []
        if folder.is_dir():
            files = [p for p in folder.glob("*.3mf")
                     if not p.name.endswith(".pre-edit-backup.3mf")]
            files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            for p in files:
                when = datetime.datetime.fromtimestamp(p.stat().st_mtime)
                entries.append(
                    (str(p), f"{p.name} - saved {when:%Y-%m-%d %H:%M}"))
        return entries


def _names_this_machine(host, names):
    """Whether a Host header (lower case) is an IP address, localhost or
    one of the names. The port is not looked at."""
    try:
        name = urllib.parse.urlsplit("//" + host).hostname or ""
    except ValueError:
        return False
    if name in LOCAL_HOSTS or name in names:
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


class AppServer(ThreadingHTTPServer):
    # None: only this computer's own window or browser may ask.
    # A set (server mode): the machine's names, see "who is asking?".
    names = None


def make_server(port, host="127.0.0.1", names=None):
    """The server, bound to localhost unless told otherwise, not yet
    running. names: the machine's names, given in server mode only.

    The caller runs serve_forever() (usually on its own thread) and
    stops it with shutdown() - the app window does exactly that when
    it closes, so nothing keeps running behind a closed window.
    """
    httpd = AppServer((host, port), Handler)
    httpd.names = names
    uploads.clear_leftovers(config_store.load().get("projects_dir"))
    return httpd


def serve(port):
    """Run the server forever on localhost only."""
    make_server(port).serve_forever()
