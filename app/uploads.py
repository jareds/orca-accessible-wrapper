"""uploads.py - files sent by the browser's own file button.

A form with files arrives as multipart/form-data. Upload reads it piece
by piece straight to disk, so a file of any size needs next to no memory,
and the server does this before it takes its lock, so other pages keep
answering meanwhile.

Files land in a folder of their own inside the projects folder: that is a
real disk (the system's temporary folder is memory on many Linux
machines), and a finished project moves out of it in no time. Whoever
handles the request calls discard() at the end, however it ended. What a
crash leaves behind is cleared away by clear_leftovers().

Server mode has no password, so there is a limit on the size of one
upload and on how full the disk may get.
"""

import re
import shutil
import tempfile
import time
import unicodedata
from pathlib import Path

from errors import ProjectError

# The most one upload may hold, all its files together. A model of twenty
# million triangles is about 1 GB.
MAX_BYTES = 2 * 1024 ** 3
MAX_FILES = 100
# Space that uploads never use up.
KEEP_FREE_BYTES = 500 * 1024 ** 2

# Ordinary form fields and part headers are held in memory.
MAX_FIELD_BYTES = 1024 * 1024
MAX_HEADER_BYTES = 16 * 1024

CHUNK = 256 * 1024
# A connection that says nothing for this long is given up.
STALL_SECONDS = 60
# How long a refused upload is still read. A browser shows the answer
# only once it has sent everything.
DRAIN_SECONDS = 120

FOLDER_NAME = "uploads-in-progress"
FOLDER_PREFIX = "upload-"
LEFTOVER_SECONDS = 24 * 60 * 60

RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\.|$)", re.I)


class UploadBroken(ConnectionError):
    """The browser stopped sending: cancelled, closed or disconnected."""


def is_upload(content_type):
    return (content_type or "").strip().lower().startswith(
        "multipart/form-data")


def size_words(count):
    if count >= 1024 ** 3:
        return f"{count / 1024 ** 3:.3g} GB"
    return f"{max(count / 1024 ** 2, 0.1):.3g} MB"


def clean_name(raw):
    """A file name from the browser, made safe on Windows and Linux: no
    folders, no characters either system refuses, not too long."""
    name = re.split(r"[/\\]", raw)[-1]
    name = unicodedata.normalize("NFC", name)
    name = "".join("_" if c in '<>:"|?*' else c for c in name
                   if unicodedata.category(c) not in ("Cc", "Cf", "Cs"))
    name = name.strip(" .")
    if not name:
        return "file"
    if RESERVED.match(name):
        name = "_" + name
    path = Path(name)
    stem, suffix = path.stem, path.suffix
    # Room is left for what gets added later, such as " (2)" and the
    # words in a backup's name.
    while len((stem + suffix).encode("utf-8")) > 150 and len(stem) > 1:
        stem = stem[:-1]
    return stem.rstrip(" .") + suffix


def free_name(folder, name):
    """folder/name, or folder/"name (2)" when that is taken."""
    path = Path(folder) / name
    n = 2
    while path.exists():
        path = Path(folder) / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    return path


def clear_leftovers(projects_dir, now=None):
    """Delete upload folders old enough that nothing uses them any more."""
    if not projects_dir:
        return
    root = Path(projects_dir) / FOLDER_NAME
    now = time.time() if now is None else now
    try:
        for folder in root.glob(FOLDER_PREFIX + "*"):
            if now - folder.stat().st_mtime > LEFTOVER_SECONDS:
                shutil.rmtree(folder, ignore_errors=True)
        root.rmdir()    # refused while something is in it
    except OSError:
        pass


class _Body:
    """The request's body: never reads past its end."""

    def __init__(self, stream, length):
        self._stream = stream
        self.left = length

    def read(self):
        if not self.left:
            return b""
        try:
            data = self._stream.read(min(CHUNK, self.left))
        except OSError as e:    # a time-out too
            raise UploadBroken(str(e))
        if not data:
            raise UploadBroken("the browser stopped sending")
        self.left -= len(data)
        return data

    def drain(self):
        """Read and forget the rest, so that the answer gets through."""
        end = time.monotonic() + DRAIN_SECONDS
        while self.left and time.monotonic() < end:
            self.read()


class Upload:
    """One multipart form: fields as {name: [values]}, like a simple
    form, and files as paths in the order they were chosen."""

    def __init__(self):
        self.fields = {}
        self.files = []
        self._folder = None
        self._body = None
        self._buffer = bytearray()

    # ---------------------------------------------------------- reading

    def receive(self, stream, headers, projects_dir, suffixes, max_files,
                refusal="", check=None):
        """Read the whole form. Raises ProjectError when it is refused
        (after reading it to its end) and UploadBroken when the browser
        is gone; either way nothing is kept.

        suffixes: the accepted file endings, in lower case. refusal: why
        nothing can be taken now, when the caller knows already. check: is
        given the fields that came before the first file, and raises
        ProjectError when the files are not worth storing.
        """
        self._check = check
        try:
            length = int(headers.get("Content-Length") or -1)
        except ValueError:
            length = -1
        if length < 0:
            raise ProjectError("The upload did not say how big it is, so "
                               "it was not accepted.")
        self._body = _Body(stream, length)
        try:
            if refusal:
                raise ProjectError(refusal)
            if length > MAX_BYTES:
                raise ProjectError(
                    f"The upload is too big ({size_words(length)}). "
                    f"{size_words(MAX_BYTES)} is the most in one go.")
            self._make_folder(projects_dir)
            boundary = headers.get_boundary()
            if not boundary:
                raise ProjectError("The upload could not be read.")
            self._read_parts(boundary.encode("latin-1", "replace"),
                             suffixes, max_files)
            self._body.drain()
        except ProjectError:
            self.discard()
            self._body.drain()
            raise
        except BaseException:
            self.discard()
            raise

    def _make_folder(self, projects_dir):
        clear_leftovers(projects_dir)
        root = Path(projects_dir) / FOLDER_NAME
        try:
            root.mkdir(parents=True, exist_ok=True)
            try:
                made = tempfile.mkdtemp(prefix=FOLDER_PREFIX, dir=root)
            except FileNotFoundError:
                # Another upload just ended and took the folder with it.
                root.mkdir(parents=True, exist_ok=True)
                made = tempfile.mkdtemp(prefix=FOLDER_PREFIX, dir=root)
            self._folder = Path(made)
        except OSError as e:
            raise ProjectError("The upload could not be stored in the "
                               f"projects folder ({e.strerror or e}).")
        self._check_space(self._body.left)

    def _check_space(self, wanted):
        if shutil.disk_usage(self._folder).free - wanted < KEEP_FREE_BYTES:
            raise ProjectError(
                "There is not enough free space for this upload on the disk "
                "with the projects folder. Nothing was kept.")

    def _until(self, mark, sink):
        """Pass everything before the next mark to sink, skip the mark."""
        while True:
            at = self._buffer.find(mark)
            if at >= 0:
                sink(bytes(self._buffer[:at]))
                del self._buffer[:at + len(mark)]
                return
            # The mark may have begun at the very end: hold that back.
            ready = len(self._buffer) - len(mark) + 1
            if ready > 0:
                sink(bytes(self._buffer[:ready]))
                del self._buffer[:ready]
            data = self._body.read()
            if not data:
                raise ProjectError("The upload was incomplete, so nothing "
                                   "was kept. Try again.")
            self._buffer += data

    def _collect(self, mark, limit):
        """What comes before the next mark, held in memory."""
        got = bytearray()

        def sink(data):
            got.extend(data)
            if len(got) > limit:
                raise ProjectError("The upload could not be read: a field "
                                   "in it is too long.")
        self._until(mark, sink)
        return bytes(got)

    def _read_parts(self, boundary, suffixes, max_files):
        mark = b"\r\n--" + boundary
        self._buffer += b"\r\n"     # the first boundary has none before it
        self._collect(mark, MAX_HEADER_BYTES)
        fields_size = 0
        while True:
            # After a boundary: "--" at the end of the form, otherwise a
            # line end, the part's headers and an empty line.
            while len(self._buffer) < 2:
                data = self._body.read()
                if not data:
                    raise ProjectError("The upload was incomplete, so "
                                       "nothing was kept. Try again.")
                self._buffer += data
            if self._buffer[:2] == b"--":
                return
            head = self._collect(b"\r\n\r\n", MAX_HEADER_BYTES).decode(
                "utf-8", "replace")
            name = _parameter(head, "name") or ""
            filename = _parameter(head, "filename")
            if filename is None:
                value = self._collect(mark, MAX_FIELD_BYTES)
                fields_size += len(name) + len(value)
                if fields_size > MAX_FIELD_BYTES:
                    raise ProjectError("The upload could not be read: its "
                                       "form is too long.")
                self.fields.setdefault(name, []).append(
                    value.decode("utf-8", "replace"))
            elif not filename:
                # The file button was left alone.
                self._collect(mark, MAX_FIELD_BYTES)
            else:
                self._read_file(clean_name(filename), mark, suffixes,
                                max_files)

    def _read_file(self, name, mark, suffixes, max_files):
        if self._check and not self.files:
            self._check(self.fields)
        if Path(name).suffix.lower() not in suffixes:
            raise ProjectError(
                f"{name} was not accepted: only "
                f"{_listed(sorted(s[1:].upper() for s in suffixes))} files "
                "can be uploaded here. Nothing was kept.")
        if len(self.files) >= max_files:
            raise ProjectError(
                "Choose one file only." if max_files == 1 else
                f"Choose at most {max_files} files in one go.")
        path = free_name(self._folder, name)
        try:
            with open(path, "xb") as out:
                def sink(data):
                    self._check_space(len(data))
                    out.write(data)
                self._until(mark, sink)
        except UploadBroken:
            raise
        except OSError as e:
            raise ProjectError(f"{name} could not be stored "
                               f"({e.strerror or e}). Nothing was kept.")
        if not path.stat().st_size:
            raise ProjectError(f"{name} is empty. Nothing was kept.")
        self.files.append(path)

    # ------------------------------------------------------- afterwards

    def move_project(self, projects_dir, taken=()):
        """Move the uploaded project into the projects folder under a name
        nothing there has, and return its new path. taken: paths that are
        about to be written by something else."""
        name = self.files[0].name
        folder = Path(projects_dir)
        n = 1
        while True:
            target = folder / (name if n == 1 else
                               f"{Path(name).stem} ({n}){Path(name).suffix}")
            n += 1
            if target in taken:
                continue
            try:
                # Creating it claims the name; replacing the empty file
                # afterwards cannot hit anybody else's.
                open(target, "xb").close()
            except FileExistsError:
                continue
            except OSError as e:
                raise ProjectError(f"{name} could not be stored in the "
                                   f"projects folder ({e.strerror or e}).")
            try:
                self.files[0].replace(target)
            except OSError as e:
                target.unlink(missing_ok=True)
                raise ProjectError(f"{name} could not be stored in the "
                                   f"projects folder ({e.strerror or e}).")
            return target

    def discard(self):
        """Delete whatever files are still here."""
        if self._folder is None:
            return
        shutil.rmtree(self._folder, ignore_errors=True)
        try:
            self._folder.parent.rmdir()     # refused while others upload
        except OSError:
            pass
        self._folder = None


def _parameter(head, name):
    """name="..." from a part's Content-Disposition line, or None.
    Browsers write a quote as %22; other programs as \\"."""
    for line in head.split("\r\n"):
        if line.lower().startswith("content-disposition:"):
            m = re.search(r';\s*' + name + r'="((?:\\"|[^"])*)"', line, re.I)
            if m:
                return m.group(1).replace('\\"', '"').replace("%22", '"')
    return None


def _listed(words):
    return (", ".join(words[:-1]) + " and " + words[-1] if len(words) > 1
            else words[0])
