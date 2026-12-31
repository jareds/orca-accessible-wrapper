"""bambuddy.py - the connection to the user's own Bambuddy.

Bambuddy (github.com/maziggy/bambuddy) runs the user's printers and has
an HTTP API. This is the one part of Orca-Accessible-Wrapper that contacts
another machine. It contacts only the address the user entered, and only
when the user presses a button.

What is known about the API was read from the source code of Bambuddy
1.3.1, and 1.4.1 answers the same. tests/fake_bambuddy.py is a stand-in
written from it.

The API key is a password. It is sent to the saved address only (so no
redirect is followed and no proxy is used), and it must never reach a
page, a link or the diagnostics log. The same goes for Bambuddy's
answers: without sign-in its list of printers has their access codes.

Everything is stdlib-only, like the rest of Orca-Accessible-Wrapper.
"""

import http.client
import json
import secrets
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request

import diagnostics
from errors import ProjectError

TIMEOUT = 10  # seconds without any answer
SEND_TIMEOUT = 120  # Bambuddy reads a new file before it answers
MAX_ANSWER = 4 * 1024 * 1024

# What the key must be allowed to do, by the names on Bambuddy's own page.
PERMISSIONS = ("Read Status", "Manage Library", "Manage Queue")

EXAMPLE = "http://bambuddy.local:8000"


class BambuddyError(ProjectError):
    """Bambuddy could not be used; the text says why in plain words."""


class Refused(BambuddyError):
    """Bambuddy answered with an error, so it did not do what was asked."""


class NotReached(BambuddyError):
    """The request never got to Bambuddy."""


class AddressProblem(BambuddyError):
    """What was typed is not an address."""


class KeyProblem(Refused):
    """The API key is missing, unusable or refused."""


def clean_address(typed):
    """What was typed or pasted as "http://name:port". A link to one of
    Bambuddy's pages is fine: only its beginning is kept."""
    text = typed.strip()
    if not text:
        raise AddressProblem("Enter Bambuddy's address.")
    wrong = AddressProblem(
        "That is not an address this program can use. Enter it as your "
        f"browser shows it, for example {EXAMPLE}.")
    if "://" not in text:
        text = "http://" + text
    if not all("!" <= c <= "~" for c in text):
        raise wrong
    try:
        parts = urllib.parse.urlsplit(text)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise wrong from None
    if (parts.scheme not in ("http", "https") or not host or port == 0
            or "@" in parts.netloc):
        raise wrong
    if ":" in host:
        host = f"[{host}]"
    return f"{parts.scheme}://{host}" + (f":{port}" if port else "")


def clean_key(typed):
    """The key without the spaces around it; "" if none was given."""
    key = typed.strip()
    if not all("!" <= c <= "~" for c in key):
        raise KeyProblem(
            "That is not an API key: it has a space or an unusual character "
            "in it. Copy the key again from Bambuddy.")
    return key


def settings(config):
    """(address, key) from the saved config; "" for what is not there."""
    saved = config.get("bambuddy")
    if not isinstance(saved, dict):
        return "", ""
    return saved.get("address") or "", saved.get("key") or ""


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """urllib would send the key along to wherever a redirect leads."""

    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({}), _NoRedirects)


def _call(address, path, key="", permission=PERMISSIONS[0], data=None,
          headers=None, timeout=None):
    """The JSON that Bambuddy answers; with data it is a POST.

    Raises BambuddyError. Refused and NotReached mean that nothing was
    done; after any other, nobody can know whether it was."""
    request = urllib.request.Request(address + path, data=data,
                                     headers=headers or {})
    if key:
        request.add_header("X-API-Key", key)
    try:
        with _opener.open(request, timeout=timeout or TIMEOUT) as answer:
            data = answer.read(MAX_ANSWER + 1)
        if len(data) > MAX_ANSWER:
            raise ValueError("too long")
        return json.loads(data)
    except urllib.error.HTTPError as e:
        with e:
            said = _detail(e)
        _log(path, f"code {e.code}")
        raise _refusal(e.code, permission, said) from None
    except (OSError, http.client.HTTPException) as e:
        reason = getattr(e, "reason", None)
        cause = reason if isinstance(reason, Exception) else e
        # Only the kind of problem: its text may name the user's server.
        _log(path, type(cause).__name__)
        # Refused connections and names that lead nowhere: certainly not
        # sent. A connection that broke or went quiet: nobody knows.
        kind = NotReached if isinstance(cause, (
            ConnectionRefusedError, socket.gaierror,
            ssl.SSLError)) else BambuddyError
        raise kind(_no_answer(cause)) from None
    except ValueError:
        _log(path, "not JSON")
        raise _not_bambuddy() from None


def _detail(error):
    """The reason in Bambuddy's own words, or ""."""
    try:
        said = json.loads(error.read(10_000)).get("detail")
    except (OSError, http.client.HTTPException, ValueError, AttributeError):
        return ""
    return " ".join(said.split())[:300] if isinstance(said, str) else ""


def _log(path, problem):
    diagnostics.log(f"Bambuddy did not give a usable answer to {path}: "
                    f"{problem}")


def _not_bambuddy():
    return BambuddyError(
        "Something answered at that address, but it is not Bambuddy. Check "
        "the address and the number after the colon, the port. Bambuddy's "
        "own port is 8000 unless it was changed.")


def _refusal(code, permission, said):
    if code == 401:
        return KeyProblem(
            "Bambuddy did not accept the API key. It may be mistyped, "
            "switched off or expired.")
    if code == 403:
        return KeyProblem(
            "Bambuddy knows the API key but does not let it do this. In "
            f"Bambuddy, allow the key {permission}, or create a new key "
            "that has it.")
    if 300 <= code < 400:
        return Refused(
            "That address leads on to another one. Open Bambuddy in your "
            "browser and enter the address that the browser then shows.")
    if code == 404:
        return Refused(f"Bambuddy says: {said}" if said and
                       said != "Not Found" else str(_not_bambuddy()))
    if 400 <= code < 500:
        return Refused(f"Bambuddy refused it: {said}" if said else
                       f"Bambuddy refused it with error {code}.")
    # An error of its own can come after the work was done.
    return BambuddyError(
        f"Bambuddy has a problem and answered with error {code}. Try again "
        "later.")


def _no_answer(cause):
    if isinstance(cause, ssl.SSLCertVerificationError):
        return ("The address begins with https, but this computer does not "
                "trust the server's certificate, so nothing was sent.")
    if isinstance(cause, ssl.SSLError):
        return ("No secure connection could be made. If Bambuddy's address "
                "begins with http in your browser, enter it that way, "
                "without the s.")
    if isinstance(cause, TimeoutError):
        return ("Bambuddy did not answer in time. Check that it is running "
                "and that the address is right.")
    return ("Bambuddy could not be reached. Check that it is running, that "
            "this computer is on the same network, and that the address is "
            "right, with the port after a colon.")


def test(address, key):
    """Try the connection: what was found, as sentences.

    Changes nothing in Bambuddy. The first question goes without the key,
    so that a wrong address never gets to see it.
    """
    about = _call(address, "/api/v1/updates/version")
    if not (isinstance(about, dict) and "repo" in about
            and isinstance(about.get("version"), str)):
        raise _not_bambuddy()
    answered = f"Bambuddy {about['version']} answered."
    sign_in = _call(address, "/api/v1/auth/status")
    if not isinstance(sign_in, dict):
        raise _not_bambuddy()
    needs_key = sign_in.get("auth_enabled") is not False
    if needs_key and not key:
        raise KeyProblem(f"{answered} It needs an API key.")
    try:
        names = [p["name"] for p in printers(address, key)]
    except BambuddyError as e:
        raise type(e)(f"{answered} {e}") from None
    said = [answered]
    if needs_key:
        said.append("It accepted the API key.")
    else:
        said.append("Sign-in is off in Bambuddy, so it does not check any "
                    "API key.")
    if not names:
        said.append("It has no printer that can be used here.")
    else:
        said.append(("Its printer is " if len(names) == 1 else
                     f"Its {len(names)} printers are ")
                    + ", ".join(names) + ".")
    if needs_key:
        said.append("This test cannot tell whether the key also has "
                    f"{PERMISSIONS[1]} and {PERMISSIONS[2]}.")
    return " ".join(said)


def printers(address, key):
    """Bambuddy's printers: [{id, name, model, nozzle_count}]."""
    found = _call(address, "/api/v1/printers/", key)
    if not isinstance(found, list):
        raise _not_bambuddy()
    # Only what is needed: without sign-in the access codes are here too.
    return [{"id": p["id"], "name": str(p["name"]),
             "model": str(p.get("model") or ""),
             "nozzle_count": p.get("nozzle_count") or 1}
            for p in found if isinstance(p, dict)
            and isinstance(p.get("id"), int) and p.get("name")]


def status(address, key, printer_id):
    """What the printer is doing and what is loaded in it."""
    found = _call(address, f"/api/v1/printers/{printer_id}/status", key)
    if not isinstance(found, dict):
        raise _not_bambuddy()
    return found


def upload(address, key, path, name):
    """Put a sliced file into Bambuddy's library; returns its id there.
    name: from send_print.upload_name, so no quotation mark is in it."""
    mark = "----" + secrets.token_hex(16)
    before = (f"--{mark}\r\nContent-Disposition: form-data; name=\"file\"; "
              f'filename="{name}"\r\n'
              "Content-Type: application/octet-stream\r\n\r\n"
              ).encode("utf-8")
    after = f"\r\n--{mark}--\r\n".encode("ascii")

    def body():
        # Hundreds of megabytes are possible, so never all in memory.
        yield before
        while chunk := source.read(1024 * 1024):
            yield chunk
        yield after

    with open(path, "rb") as source:
        size = source.seek(0, 2)
        source.seek(0)
        answer = _call(
            address, "/api/v1/library/files", key, PERMISSIONS[1], body(),
            {"Content-Type": f"multipart/form-data; boundary={mark}",
             "Content-Length": str(len(before) + size + len(after))},
            SEND_TIMEOUT)
    if not isinstance(answer, dict) or not isinstance(answer.get("id"), int):
        raise _not_bambuddy()
    return answer["id"]


def queue(address, key, file_id, printer_id, plate, mapping, use_ams, wait):
    """Queue a file of the library. wait: until someone starts it.
    Returns True when it waits for that."""
    answer = _call(
        address, "/api/v1/queue/", key, PERMISSIONS[2],
        json.dumps({"library_file_id": file_id, "printer_id": printer_id,
                    "plate_id": plate, "ams_mapping": mapping,
                    "use_ams": use_ams, "manual_start": wait}).encode(),
        {"Content-Type": "application/json"}, SEND_TIMEOUT)
    if not isinstance(answer, dict) or not isinstance(answer.get("id"), int):
        raise _not_bambuddy()
    # Bambuddy can be set to let nothing start by itself.
    return bool(answer.get("manual_start"))
