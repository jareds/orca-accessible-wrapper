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
import ssl
import urllib.error
import urllib.parse
import urllib.request

import diagnostics
from errors import ProjectError

TIMEOUT = 10  # seconds without any answer
MAX_ANSWER = 4 * 1024 * 1024

# What the key must be allowed to do, by the names on Bambuddy's own page.
PERMISSIONS = ("Read Status", "Manage Library", "Manage Queue")

EXAMPLE = "http://bambuddy.local:8000"


class BambuddyError(ProjectError):
    """Bambuddy could not be used; the text says why in plain words."""


class AddressProblem(BambuddyError):
    """What was typed is not an address."""


class KeyProblem(BambuddyError):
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


def _get(address, path, key=""):
    """The JSON that Bambuddy answers. Raises BambuddyError."""
    request = urllib.request.Request(address + path)
    if key:
        request.add_header("X-API-Key", key)
    try:
        with _opener.open(request, timeout=TIMEOUT) as answer:
            data = answer.read(MAX_ANSWER + 1)
        if len(data) > MAX_ANSWER:
            raise ValueError("too long")
        return json.loads(data)
    except urllib.error.HTTPError as e:
        e.close()
        _log(path, f"code {e.code}")
        raise _refusal(e.code) from None
    except (OSError, http.client.HTTPException) as e:
        reason = getattr(e, "reason", None)
        cause = reason if isinstance(reason, Exception) else e
        # Only the kind of problem: its text may name the user's server.
        _log(path, type(cause).__name__)
        raise BambuddyError(_no_answer(cause)) from None
    except ValueError:
        _log(path, "not JSON")
        raise _not_bambuddy() from None


def _log(path, problem):
    diagnostics.log(f"Bambuddy did not give a usable answer to {path}: "
                    f"{problem}")


def _not_bambuddy():
    return BambuddyError(
        "Something answered at that address, but it is not Bambuddy. Check "
        "the address and the number after the colon, the port. Bambuddy's "
        "own port is 8000 unless it was changed.")


def _refusal(code):
    if code == 401:
        return KeyProblem(
            "Bambuddy did not accept the API key. It may be mistyped, "
            "switched off or expired.")
    if code == 403:
        return KeyProblem(
            "Bambuddy knows the API key but does not let it see the "
            f"printers. In Bambuddy, allow the key {PERMISSIONS[0]}, or "
            "create a new key that has it.")
    if 300 <= code < 400:
        return BambuddyError(
            "That address leads on to another one. Open Bambuddy in your "
            "browser and enter the address that the browser then shows.")
    if code == 404:
        return _not_bambuddy()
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
    about = _get(address, "/api/v1/updates/version")
    if not (isinstance(about, dict) and "repo" in about
            and isinstance(about.get("version"), str)):
        raise _not_bambuddy()
    answered = f"Bambuddy {about['version']} answered."
    sign_in = _get(address, "/api/v1/auth/status")
    if not isinstance(sign_in, dict):
        raise _not_bambuddy()
    needs_key = sign_in.get("auth_enabled") is not False
    if needs_key and not key:
        raise KeyProblem(f"{answered} It needs an API key.")
    try:
        printers = _get(address, "/api/v1/printers/", key)
    except BambuddyError as e:
        raise type(e)(f"{answered} {e}") from None
    if not isinstance(printers, list):
        raise _not_bambuddy()
    names = [str(p["name"]) for p in printers
             if isinstance(p, dict) and p.get("name")]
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
