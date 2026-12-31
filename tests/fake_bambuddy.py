"""fake_bambuddy.py - a stand-in for Bambuddy on 127.0.0.1.

It answers as the source code of Bambuddy 1.3.1 says the real one does:
which addresses are open without a key, what a wrong or a limited key
gets, and the shape of the answers. It knows no printer and cannot print.
What it refuses, the real one refuses too.
"""

import email
import email.policy
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "bb_a-key-only-for-tests"
ACCESS_CODE = "code-only-for-tests"


def tray(number, material, colour):
    return {"id": number, "tray_type": material, "tray_color": colour,
            "exists": True, "state": 11}


class FakeBambuddy:
    """Change the attributes to change its answers. requests: every
    (method, path, key that came with it)."""

    def __init__(self):
        self.version = "1.3.1"
        self.sign_in = True
        self.permissions = {"can_read_status", "can_manage_library",
                            "can_queue"}
        self.printers = [{"id": 1, "name": "Mini", "model": "A1 Mini",
                          "nozzle_count": 1}]
        self.status = {
            "id": 1, "name": "Mini", "connected": True, "state": "IDLE",
            "awaiting_plate_clear": False,
            "nozzles": [{"nozzle_type": "stainless_steel",
                         "nozzle_diameter": "0.4"}],
            "ams": [{"id": 0, "ams_type": 2, "tray": [
                tray(0, "PLA", "FFFFFFFF"), tray(1, "PETG", "000000FF"),
                tray(2, "PLA", "F2754EFF"),
                {"id": 3, "tray_type": None, "tray_color": None, "state": 9,
                 "exists": False}]}],
            "vt_tray": [{"id": 254, "tray_type": "", "tray_color":
                         "00000000"}]}
        self.review = False  # nothing starts by itself (#1620 there)
        self.files = {}      # id: (name, bytes)
        self.queue = []      # what was asked for, one dict each
        self.delay = 0       # seconds before a queue request is done
        self.hang_up = set() # paths that are done, but get no answer
        self.instead = {}    # path: (code, headers, bytes)
        self.requests = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                key = self.headers.get("X-API-Key")
                self.answer("GET", key, fake.instead.get(self.path)
                            or fake._answer(self.path, key))

            def do_POST(self):
                key = self.headers.get("X-API-Key")
                body = self.rfile.read(int(self.headers["Content-Length"]))
                answer = (fake.instead.get(self.path)
                          or fake._post(self.path, key, self.headers, body))
                self.answer("POST", key, answer)

            def answer(self, method, key, answer):
                fake.requests.append((method, self.path, key))
                if self.path in fake.hang_up:
                    self.close_connection = True
                    return
                code, headers, data = answer
                self.send_response(code)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        threading.Thread(target=self._httpd.serve_forever, args=(0.02,),
                         daemon=True).start()

    def close(self):
        self._httpd.shutdown()
        self._httpd.server_close()

    def _answer(self, path, key):
        if path == "/api/v1/updates/version":
            return self._json({"version": self.version,
                               "repo": "maziggy/bambuddy"})
        if path == "/api/v1/auth/status":
            return self._json({"auth_enabled": self.sign_in,
                               "requires_setup": False})
        if self.sign_in and key != KEY:
            return self._json({"detail": "Authentication required"}, 401)
        if path == "/api/v1/printers/":
            if self.sign_in and "can_read_status" not in self.permissions:
                return self._json({"detail": "API key does not have "
                                   "'can_read_status' permission"}, 403)
            # Without sign-in the answer has every printer's access code.
            return self._json(self.printers if self.sign_in else [
                {**p, "access_code": ACCESS_CODE} for p in self.printers])
        if path.startswith("/api/v1/printers/") and path.endswith("/status"):
            if path.split("/")[4] in [str(p["id"]) for p in self.printers]:
                return self._json(self.status)
            return self._json({"detail": "Printer not found"}, 404)
        return self._json({"detail": "Not Found"}, 404)

    def _post(self, path, key, headers, body):
        if self.sign_in and key != KEY:
            return self._json({"detail": "Authentication required"}, 401)
        needed = {"/api/v1/library/files": "can_manage_library",
                  "/api/v1/queue/": "can_queue"}.get(path)
        if needed is None:
            return self._json({"detail": "Not Found"}, 404)
        if self.sign_in and needed not in self.permissions:
            return self._json({"detail": f"API key does not have '{needed}' "
                               "permission"}, 403)
        if needed == "can_manage_library":
            return self._store(headers, body)
        time.sleep(self.delay)
        wanted = json.loads(body)
        if wanted["printer_id"] not in [p["id"] for p in self.printers]:
            return self._json({"detail": "Printer not found"}, 400)
        if wanted["library_file_id"] not in self.files:
            return self._json({"detail": "Library file not found"}, 404)
        assert all(type(n) is int for n in wanted["ams_mapping"])
        self.queue.append(wanted)
        return self._json({"id": len(self.queue), "status": "pending",
                           "waiting_reason": None,
                           "manual_start": wanted["manual_start"]
                           or self.review})

    def _store(self, headers, body):
        message = email.message_from_bytes(
            b"Content-Type: " + headers["Content-Type"].encode() + b"\r\n\r\n"
            + body, policy=email.policy.HTTP)
        (part,) = message.iter_parts()
        assert part.get_param("name", header="content-disposition") == "file"
        name = part.get_filename()
        if any(c in '<>:"/\\|?*' or c < " " for c in name):
            return self._json({"detail": "Filename contains invalid "
                               "character"}, 400)
        file_id = 70 + len(self.files)
        self.files[file_id] = (name, part.get_payload(decode=True))
        return self._json({"id": file_id, "filename": name,
                           "file_type": "gcode.3mf"})

    @staticmethod
    def _json(value, code=200):
        return (code, {"Content-Type": "application/json"},
                json.dumps(value).encode("utf-8"))
