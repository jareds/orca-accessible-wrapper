"""fake_bambuddy.py - a stand-in for Bambuddy on 127.0.0.1.

It answers as the source code of Bambuddy 1.3.1 says the real one does:
which addresses are open without a key, what a wrong or a limited key
gets, and the shape of the answers. It knows no printer and cannot print.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "bb_a-key-only-for-tests"
ACCESS_CODE = "code-only-for-tests"


class FakeBambuddy:
    """Change the attributes to change its answers. requests: every
    (method, path, key that came with it)."""

    def __init__(self):
        self.version = "1.3.1"
        self.sign_in = True
        self.permissions = {"can_read_status", "can_manage_library",
                            "can_queue"}
        self.printers = [{"id": 1, "name": "Mini", "model": "A1 Mini"}]
        self.instead = {}   # path: (code, headers, bytes)
        self.requests = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                key = self.headers.get("X-API-Key")
                fake.requests.append(("GET", self.path, key))
                code, headers, data = (fake.instead.get(self.path)
                                       or fake._answer(self.path, key))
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
        return self._json({"detail": "Not Found"}, 404)

    @staticmethod
    def _json(value, code=200):
        return (code, {"Content-Type": "application/json"},
                json.dumps(value).encode("utf-8"))
