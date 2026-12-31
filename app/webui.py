"""webui.py - every Orca-Accessible-Wrapper screen as server-rendered HTML.

Design rules, applied everywhere:

- One h1 per page saying where you are; h2/h3 below - navigable by
  screen-reader heading keys.
- Landmarks: banner (app header), nav (editor tabs), main (content).
- Only real HTML controls with programmatic labels; no click-only divs.
- Status messages appear in a live region (role="status") near the top,
  so screen readers announce them after each action, AND visibly.
- Plain language first, raw setting keys as secondary detail.

Pages are ordinary full page loads (forms + redirects); the only
JavaScript in the app is comfort layers (static/app.js) and the 3D
views. Server-rendered pages are the sturdiest thing a screen reader
can meet, which is why Orca-Accessible-Wrapper is built this way.
"""

from html import escape as esc


import bambuddy
import filedialog
import geometry
import layer_events
import orca_engine
import orca_program
import send_print
import settings_catalog
from version import BUILD, VERSION
import step_mesh
import toolpath
import uploads
import viewport
# The editor's tab list: (url part, shown name).
EDITOR_TABS = [
    ("quality", "Quality"),
    ("strength", "Strength"),
    ("support", "Support"),
    ("speed", "Speed"),
    ("adhesion", "Adhesion"),
    ("multimaterial", "Multimaterial"),
    ("others", "Others"),
    ("filaments", "Filaments"),
    ("presets", "Printer and presets"),
    ("placement", "Placement"),
    ("layers", "Pauses and filament changes"),
    ("all", "All settings"),
    ("backups", "Backups"),
]


# ------------------------------------------------------------- page shell


def page(title, body, msg=None, project=None, wide=False, scripts=(),
         head=""):
    """Wrap body HTML in the full document: banner, status region, main.

    wide: the editor pages that carry the 3D view use the wider
    two-column measure; every other page keeps the reading width.
    scripts: extra static scripts (the 3D viewport, the toolpath
    preview) loaded after app.js - only the pages that need them pay
    for them. head: extra head markup (the preview's self-refresh
    while its parse runs).
    """
    # The message is rendered visibly right away (works without any
    # JavaScript); app.js additionally re-inserts it into the live region
    # a moment after load, because screen readers only announce live
    # region CHANGES, not content that was already on the page.
    # tabindex="-1" lets app.js move focus here when the control the
    # user was on no longer exists after an action (e.g. the Save button
    # goes disabled once everything is saved) - landing on the result
    # message instead of the top of the page.
    status = (f'<div role="status" class="status" id="status" tabindex="-1" '
              f'data-msg="{esc(msg or "")}">{esc(msg or "")}</div>')
    project_note = (
        f'<span class="project-note">Editing: {esc(project)}</span>'
        if project else ""
    )
    extra = "".join('\n<script src="/static/' + esc(name) + '"></script>'
                    for name in scripts)
    main_class = ' class="wide"' if wide else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{esc(title)} - Orca-Accessible-Wrapper</title>
<link rel="stylesheet" href="/static/style.css">{head}
</head>
<body>
<header class="banner">
  <a class="app-name" href="/"><span class="app-mark" aria-hidden="true"></span>Orca-Accessible-Wrapper</a>
  {project_note}
  <nav aria-label="Orca-Accessible-Wrapper">
    <ul>
      <li><a href="/">Home</a></li>
      <li><a href="/files">Open a project</a></li>
      <li><a href="/setup">Settings</a></li>
      <li><a href="/tour">Help and tour</a></li>
      <li><a href="/diagnostics">Diagnostics</a></li>
    </ul>
  </nav>
</header>
{status}
<main{main_class}>
{body}
</main>
<script src="/static/app.js"></script>{extra}
</body>
</html>"""


def browse_button(field_id, kind, what):
    """A Browse button for a path field: app.js shows it and, when it is
    pressed, opens Windows' Open dialog (POST /browse) and puts the
    chosen path into the field. Hidden without script, where the field
    still takes a typed or pasted path as always. Left out where no
    dialog can open in front of the user (filedialog.enabled)."""
    if not filedialog.enabled:
        return ""
    return (f'<button type="button" class="browse-button" hidden '
            f'data-browse-for="{esc(field_id)}" '
            f'data-browse-kind="{esc(kind)}">Browse for {esc(what)}'
            '</button>')


def _file_field(field_id, label, accept, multiple=True, form=""):
    """The browser's own file button. Its form needs _UPLOAD_FORM.
    form: the id of a form elsewhere on the page that it belongs to."""
    return (f'<label for="{esc(field_id)}">{esc(label)}</label>'
            f'<input type="file" id="{esc(field_id)}" name="files" '
            f'accept="{esc(accept)}"{" multiple" if multiple else ""}'
            + (f' form="{esc(form)}"' if form else "") + '>')


# What a form with a file button carries. app.js then sends the files
# itself, to say how far it is; without script the browser does.
_UPLOAD_FORM = ('enctype="multipart/form-data" data-upload '
                f'data-max-bytes="{uploads.MAX_BYTES}" '
                f'data-max-words="{uploads.size_words(uploads.MAX_BYTES)}"')
_MODEL_FILES = ".stl,.step,.stp,.obj"


def _empty_plates_html(session, return_to):
    """The empty-plate warning with its Remove button, or "".

    A form of its own - pages place it outside their other forms.
    Objects the file lists on no plate come first: they make their
    plate look empty, and putting them on it is the fix."""
    unplaced_html = _unplaced_objects_html(session, return_to)
    finder = getattr(session, "empty_plates", None)
    empty = finder() if finder else []
    if not empty:
        return unplaced_html
    if len(empty) == 1:
        which = f"Plate {esc(empty[0])} has nothing on it"
    else:
        which = ("Plates " + ", ".join(esc(p) for p in empty[:-1])
                 + f" and {esc(empty[-1])} have nothing on them")
    return (unplaced_html
            + f'<div class="unsaved-note"><p>{which}. An empty plate '
            "gives the slicer nothing to slice. "
            "Removing it moves the plates after it up a place.</p>"
            + _button_form("/project/remove-empty-plates",
                           "Remove the empty plates",
                           hidden={"return_to": return_to})
            + "</div>")


def _unplaced_objects_html(session, return_to):
    """The warning for objects no plate lists, with its button, or ""."""
    finder = getattr(session, "unplaced_objects", None)
    unplaced = finder() if finder else []
    if not unplaced:
        return ""
    names = {o["id"]: o["name"] for o in session.objects()}
    listed = ", ".join(esc(names.get(i, i)) for i in unplaced)
    one = len(unplaced) == 1
    return (f'<div class="unsaved-note"><p>{listed} '
            + ("is" if one else "are")
            + " not listed on any plate in the file, so its plate looks "
            "empty, the slicer finds nothing to slice there, and moving "
            "or copying is refused. Putting "
            + ("it" if one else "them")
            + " on the plate "
            + ("it stands" if one else "they stand")
            + " on fixes the file; nothing moves.</p>"
            + _button_form("/project/place-unplaced",
                           "Put the objects on their plates",
                           hidden={"return_to": return_to})
            + "</div>")


def _button_form(action, label, hidden=None, cls="", confirm_note=None):
    """A one-button POST form - the accessible way to make action links."""
    fields = "".join(
        f'<input type="hidden" name="{esc(k)}" value="{esc(str(v))}">'
        for k, v in (hidden or {}).items()
    )
    note = f'<p class="hint">{esc(confirm_note)}</p>' if confirm_note else ""
    return (f'<form method="post" action="{esc(action)}" class="inline-form">'
            f'{fields}{note}<button class="{cls}">{esc(label)}</button></form>')


# ---------------------------------------------------------------- screens


def render_setup(config, detected_exe, default_projects, configured=False,
                 msg=None):
    """Where OrcaSlicer and the projects folder are: the first thing a
    new user sees, later reachable as Settings."""
    exe_value = config.get("slicer_exe") or detected_exe or ""
    if config.get("slicer_exe"):
        exe_note = "The full path to OrcaSlicer's program."
    elif detected_exe:
        exe_note = (f"Orca-Accessible-Wrapper found OrcaSlicer at "
                    f"{esc(detected_exe)}. If that is right, leave the "
                    "field as it is.")
    else:
        exe_note = ("OrcaSlicer was not found in its standard install "
                    "places. If it is not installed yet, install it first; "
                    "it is a free download from github.com/OrcaSlicer/OrcaSlicer. "
                    "Otherwise "
                    "give the full path to its program, for example "
                    f"{esc(orca_program.EXE_EXAMPLE)}")
    projects_value = config.get("projects_dir") or default_projects
    if configured:
        heading = "<h1>Orca-Accessible-Wrapper settings</h1>"
        intro = ('<p>Your printers have <a href="/printers">a page of their '
                 "own</a>, and so has "
                 '<a href="/bambuddy">the connection to Bambuddy</a>.</p>')
        button = "Save settings"
    else:
        heading = "<h1>Welcome to Orca-Accessible-Wrapper</h1>"
        intro = ("<p>Two questions to get going, then you choose your "
                 "printer. You can change every answer later, under "
                 "Settings.</p>")
        button = "Save and continue"
    body = f"""
{heading}
{intro}
<form method="post" action="/setup">
  <h2>Where is OrcaSlicer installed?</h2>
  <p id="exe-note">{exe_note}</p>
  <label for="slicer_exe">OrcaSlicer program path</label>
  <input type="text" id="slicer_exe" name="slicer_exe"
         value="{esc(exe_value)}" size="60" aria-describedby="exe-note">
  {browse_button("slicer_exe", "exe", "the program")}
  <h2>Where should print projects live?</h2>
  <p id="projects-note">New projects are created in this folder, and the
  Open a project page lists what is in it. The folder is created if it
  does not exist.</p>
  <label for="projects_dir">Projects folder</label>
  <input type="text" id="projects_dir" name="projects_dir"
         value="{esc(projects_value)}" size="60" required
         aria-describedby="projects-note">
  {browse_button("projects_dir", "folder", "the folder")}
  <p><button class="primary" id="btn-finish-setup">{button}</button></p>
</form>
"""
    return page("Settings" if configured else "Setup", body, msg=msg)


def render_bambuddy(address, saved, has_key, address_problem="",
                    key_problem="", msg=None):
    """Bambuddy's address and API key.

    address: what the field shows. saved, has_key: whether an address and
    a key are saved. The key itself is never given to this page.
    """
    def wrong(problem, first=True):
        return (' aria-invalid="true"' + (" autofocus" if first else "")
                if problem else "")
    key_note = ("An API key is saved. Leave this empty to keep it."
                if has_key else
                "Leave this empty only if sign-in is off in Bambuddy."
                if saved else "")
    allowed = ", ".join(bambuddy.PERMISSIONS[:-1])
    remove = _button_form(
        "/bambuddy", "Remove the address and the key",
        hidden={"action": "remove"}) if saved else ""
    body = f"""
<h1>Connection to Bambuddy</h1>
<p>Bambuddy is a separate program that runs your printers. If you use it,
enter its address here. The page with the result of slicing then has a
button that sends the print to Bambuddy.</p>
<p>This program contacts Bambuddy only when you press a button for it.</p>
<form method="post" action="/bambuddy">
<div class="setting-row">
  <label for="bambuddy-address">Bambuddy's address</label>
  <p class="error" id="address-problem">{esc(address_problem)}</p>
  <p class="hint" id="address-note">As your browser shows it, for example
  {esc(bambuddy.EXAMPLE)}</p>
  <input type="text" id="bambuddy-address" name="address" size="40" required
   autocomplete="off" spellcheck="false" value="{esc(address)}"
   aria-describedby="address-problem address-note"{wrong(address_problem)}>
</div>
<div class="setting-row">
  <label for="bambuddy-key">API key</label>
  <p class="error" id="key-problem">{esc(key_problem)}</p>
  <p class="hint" id="key-note">{esc(key_note)} Create the key in Bambuddy's
  settings, under API Keys, and allow it {esc(allowed)} and
  {esc(bambuddy.PERMISSIONS[-1])}. It is stored on this computer and not
  shown again.</p>
  <input type="password" id="bambuddy-key" name="key" size="40"
   autocomplete="new-password"
   aria-describedby="key-problem key-note"{wrong(key_problem,
                                                 not address_problem)}>
</div>
<p><button class="primary" id="btn-bambuddy-save" name="action"
 value="save">Save</button>
<button id="btn-bambuddy-test" name="action" value="test">Save and
test</button></p>
</form>
{remove}
<p><a href="/setup">Settings</a></p>
"""
    return page("Connection to Bambuddy", body, msg=msg)


def render_printers(mine, makers, maker, search, found, total, problem="",
                    first=False, msg=None):
    """Your printers, and every printer OrcaSlicer supports.

    mine: the names the user chose. makers: (id, shown name, number of
    printers). maker, search: what was asked for. found: the printers to
    list, or None when nothing was asked; total: how many there were
    before the list was cut short. problem: why there is no list.
    """
    if mine:
        rows = "".join(
            "<li>" + esc(name) + " "
            + _button_form("/printers", f"Remove {name}",
                           hidden={"action": "remove", "printer": name})
            + "</li>" for name in mine)
        yours = f'<ul class="plain-list">{rows}</ul>'
        if first:
            yours += ('<p><a class="button primary" href="/tour?first=1">'
                      "Continue to the tour</a></p>")
        else:
            yours += ('<p><a class="button primary" href="/start">Start a '
                      "new print job</a></p>")
    else:
        yours = ("<p>None chosen yet. Choose your printer from the list "
                 "below. If your printer has more than one nozzle size, "
                 "choose the one with the nozzle that is fitted.</p>")
    options = ['<option value="">Every manufacturer</option>']
    for value, name, count in makers:
        chosen = " selected" if value == maker else ""
        options.append(f'<option value="{esc(value)}"{chosen}>{esc(name)} '
                       f"({count})</option>")
    everything = sum(count for _v, _n, count in makers)

    results = ""
    if found is not None:
        where = next((n for v, n, _c in makers if v == maker), "")
        about = " ".join(filter(None, (
            f"from {where}" if where else "",
            f"matching {search}" if search else "")))
        if found:
            count = f"{total} printer{'' if total == 1 else 's'}"
            cut = (f"<p>These are the first {len(found)}. Choose a "
                   "manufacturer or add a word to the search to narrow "
                   "them down.</p>" if total > len(found) else "")
            checked = " checked" if len(found) == 1 else ""
            radios = "".join(
                '<label class="radio-row"><input type="radio" '
                f'name="printer" value="{esc(name)}"{checked}> '
                + esc(name)
                + (" (already one of yours)" if name in mine else "")
                + "</label>" for name in found)
            results = f"""
<h2 id="found" tabindex="-1">{esc(f"{count} {about}")}</h2>
{cut}
<form method="post" action="/printers">
  <input type="hidden" name="maker" value="{esc(maker)}">
  <input type="hidden" name="q" value="{esc(search)}">
  <fieldset>
    <legend>Printer and nozzle size</legend>
    {radios}
  </fieldset>
  <button class="primary" id="btn-add-printer">Add to my printers</button>
</form>"""
        else:
            results = (f'\n<h2 id="found" tabindex="-1">No printer {esc(about)}</h2>'
                       "<p>Try fewer words, or choose the manufacturer "
                       "without a search.</p>")
    choose = f"""
<h2>Choose from every printer OrcaSlicer supports</h2>
<p>{everything} printers, counting each nozzle size separately. Choose a
manufacturer, type part of the name, or both.</p>
<form method="get" action="/printers#found">
  <p><label for="maker">Manufacturer</label><br>
  <select id="maker" name="maker">{"".join(options)}</select></p>
  <p><label for="q">Part of the name, for example "mini 0.4"</label><br>
  <input type="text" id="q" name="q" value="{esc(search)}"></p>
  <button id="btn-show-printers">Show printers</button>
</form>
{results}"""
    if problem:
        choose = f'<p class="unsaved-note">{esc(problem)}</p>'
    body = f"""
<h1>Printers</h1>
<h2>Your printers</h2>
{yours}
{choose}
<p><a href="/">Home</a></p>
"""
    return page("Printers", body, msg=msg)


def render_home(recents, printers, msg=None):
    """Home. recents: list of (path, display_line)."""
    recent_html = ""
    if recents:
        items = "".join(
            "<li>"
            + _button_form("/open", display, hidden={"path": path})
            + "</li>"
            for path, display in recents
        )
        recent_html = f"""
<h2>Recent projects</h2>
<ul class="plain-list">{items}</ul>"""

    mine = (f"Yours: {', '.join(printers)}." if printers
            else "None chosen yet - choose yours first.")
    body = f"""
<div class="hero">
<h1>Orca-Accessible-Wrapper</h1>
<p>OrcaSlicer, made accessible. Print jobs are created, edited and sliced
right here, ending in a G-code file for your printer. Getting that file
to the printer is up to you.</p>
<h2>Start</h2>
<div class="actions">
<a class="button primary" href="/start">Start a new print job</a>
<a class="button" href="/files">Open a project file</a>
</div>
</div>
{recent_html}
<h2>More</h2>
<ul class="link-cards">
<li><a href="/tour"><strong>Help and tour</strong> How Orca-Accessible-Wrapper
works and how to move around it - read it any time.</a></li>
<li><a href="/printers"><strong>Printers</strong> {esc(mine)}</a></li>
<li><a href="/setup"><strong>Settings</strong> Where OrcaSlicer and your
projects folder are.</a></li>
<li><a href="/diagnostics"><strong>Diagnostics</strong> What
Orca-Accessible-Wrapper has been doing, for when something seems off.</a></li>
<li><a href="/limits"><strong>What Orca-Accessible-Wrapper cannot edit</strong>
Honest limits and their workarounds.</a></li>
</ul>
<p class="hint">Version {esc(VERSION)}. Free software under the GNU
General Public License, version 3, with no warranty. Based on
AccessSlice by Edis Adilovic.</p>
"""
    return page("Home", body, msg=msg)


# ---------------------------------------------------------------- tour

TOUR_TABS = {
    "quality": ("Layer height, walls, top and bottom layers, seams, surface "
                "finish - the settings that decide how the print looks and "
                "how long it takes."),
    "strength": ("Infill pattern and density, wall count, the things that "
                 "make a part strong or light."),
    "support": ("Whether supports are on, their type (normal or tree), the "
                "overhang angle that triggers them, and how easily they "
                "come off."),
    "speed": ("Print speeds and accelerations, per feature. Slower is "
              "usually prettier; the defaults are safe."),
    "adhesion": ("Brim, skirt and raft - how the first layer holds the "
                 "plate."),
    "multimaterial": ("The prime tower, flushing and which filament prints "
                      "walls, infill or surfaces - for prints with more "
                      "than one filament."),
    "others": ("Print sequence, spiral vase, timelapse, fuzzy skin and "
               "other less common settings."),
    "filaments": ("Which filament prints each object (numbered as in "
                  "the project's filament list), temperatures, flow, "
                  "flushing and the prime tower."),
    "presets": ("The printer, the print profile and each filament's "
                "preset from OrcaSlicer's own library - the same choices "
                "its own window offers."),
    "placement": ("Where every object sits on the plate, in millimetres "
                  "and in words, with rotate, scale, arrange, auto-orient, "
                  "a choice of which side faces down (the largest flat "
                  "side, upside down and more) and move-to-plate - "
                  "including a new plate - and a button that removes "
                  "empty plates. Copies of "
                  "an object, removing an object and adding another model "
                  "file live here too; what does not fit on a plate can "
                  "spill onto new plates. A 3D view mirrors it for "
                  "sighted users; nothing exists only in the picture."),
    "layers": ("A pause after a height, to put a magnet, a nut, a coin "
               "or a tag into the print, or a filament change from a "
               "height on - with the layer it lands on and what is "
               "printed just before and after, in words, and a finder "
               "for the heights where a hidden pocket gets its roof."),
    "all": ("Every setting in the project, searchable by plain words or "
            "by the slicer's own key name - nothing is out of reach."),
    "backups": ("Every earlier version Orca-Accessible-Wrapper saved, restorable with "
                "one button. Restoring is itself undoable."),
}


def render_tour(first=False, msg=None):
    """The guided tour: what Orca-Accessible-Wrapper is, how a job flows, how to
    move around it with a screen reader, what every page and tab is
    for, and where to look when something is off. Shown once after
    setup (skippable) and reachable any time from Help and tour."""
    if first:
        top = ("<p>This tour takes a few minutes. You can skip it now and "
               "come back any time from the <strong>Help and tour</strong> "
               "link in the top navigation.</p>"
               + _button_form("/tour/done", "Skip the tour"))
        bottom = _button_form("/tour/done", "Start using Orca-Accessible-Wrapper",
                              cls="primary")
    else:
        top = ""
        bottom = '<p><a href="/">Home</a></p>'
    tabs = "".join(
        f'<h3 id="tab-{tab_id}">{esc(name)}</h3><p>{esc(TOUR_TABS[tab_id])}'
        f' <a href="/project/{tab_id}#tab-heading">Open the {esc(name)} '
        f"tab</a> (when a project is open).</p>"
        for tab_id, name in EDITOR_TABS)
    body = f"""
<h1>Welcome to Orca-Accessible-Wrapper</h1>
{top}
<h2 id="tour-what">What Orca-Accessible-Wrapper is</h2>
<p>Orca-Accessible-Wrapper prepares 3D prints without the slicer's mouse-only
screens. A slicer project is a file full of plain text, so every
setting in it - layer height, walls, infill, supports, filaments,
where each object sits - can be read and changed as text. Orca-Accessible-Wrapper
shows all of that as ordinary web-style pages that screen readers
read, slices the project with OrcaSlicer's own slicing engine,
and gives you the G-code file to print. OrcaSlicer must be
installed; Orca-Accessible-Wrapper never replaces its engine, only its screens.</p>

<h2 id="tour-flow">How a print job flows</h2>
<ol>
<li><strong>Start a new print job</strong> from the home page: choose
one of your printers and choose one or more model files (STL, STEP
or OBJ). Orca-Accessible-Wrapper builds the project itself. Or <strong>Open a
project file</strong> you saved earlier.</li>
<li><strong>Edit</strong> on the tabs - quality, strength, supports,
adhesion, filaments, placement, everything. Changes are staged first
and saved together, with a backup of the file you started from.</li>
<li><strong>Slice now</strong> on the Slice page. Warnings
you would want to hear come first, in words; then the slice runs and
the report tells you the print time, the filament used, and anything
the engine complained about. A layer-by-layer preview is one link
away.</li>
<li><strong>Download the G-code</strong> from the report, and take it to
the printer the way you like - a memory card, a USB drive, or the
printer's own software. Orca-Accessible-Wrapper does not talk to printers.</li>
</ol>

<h2 id="tour-navigation">Moving around with a screen reader</h2>
<ul>
<li><strong>Landmarks.</strong> Every page has a banner (the app name
and the top navigation, a landmark named "Orca-Accessible-Wrapper"), and a main
region. Editor pages add a second navigation named "Project sections"
- the tabs. The landmark key jumps between them.</li>
<li><strong>Headings.</strong> Each page has one level-1 heading; the
sections below are level 2, settings groups level 3. The heading key
is the fastest way through a long tab.</li>
<li><strong>Tabs.</strong> The tab links land you straight on the
content heading of the next tab, past the summary and the tab list.</li>
<li><strong>Buttons and results.</strong> After any button, the result
is spoken and shown in a status line near the top, and the focus
stays on the control you pressed - or moves to the status line when
that control has gone. You never land back at the top of the page.</li>
<li><strong>Fields.</strong> Every field has a label, a unit where one
applies, and a help text read with it. Values stay exactly as the
slicer stores them ("0.2", "15%"), so nothing is reformatted behind
your back.</li>
<li><strong>Questions.</strong> When the slicer would have asked you
something in a dialog (millimetres or percent), Orca-Accessible-Wrapper
asks the same question as a page with Yes and No.</li>
<li><strong>Pictures.</strong> The 3D view and the sliced preview are
mirrors for sighted users. Every fact in them is also in words on the
same page, and nothing inside a picture can take the focus.</li>
<li><strong>Zoom and themes.</strong> The pages reflow up to 400%
zoom without sideways scrolling and follow your light or dark
setting.</li>
</ul>

<h2 id="tour-pages">The pages</h2>
<ul>
<li><strong>Home</strong> - the two Start buttons, recent projects, and
the links below.</li>
<li><strong>Start a new print job</strong> - printer choice and the
model file, then straight into the editor.</li>
<li><strong>Open a project file</strong> - the projects folder
newest first, plus any path you type.</li>
<li><strong>Printers</strong> - your own printers, and the list of every
printer OrcaSlicer supports to add more from.</li>
<li><strong>Settings</strong> - which projects folder, and where
OrcaSlicer's program is.</li>
<li><strong>Slice</strong> - reached from the editor's bottom bar: the
warnings, Slice now, the report, the G-code download.</li>
<li><strong>Diagnostics</strong> - a dated log of what Orca-Accessible-Wrapper did,
with the technical details of any error, ready to paste into a bug
report.</li>
<li><strong>What Orca-Accessible-Wrapper cannot edit</strong> - the honest limits
(painted supports and seams, the slicer's own previews) and the
workaround for each.</li>
</ul>

<h2 id="tour-tabs">The editor tabs</h2>
<p>Every tab shows the settings that matter most for its topic in plain
language, then an "All other" section with the rest of the settings on
that topic, so nothing is hidden. Each tab's heading carries a link
back to this section.</p>
{tabs}
<h3 id="tab-review">Review changes</h3>
<p>Every staged change in one list, each with its old and new value,
discardable one by one or all at once, then Save. Saving backs up the
file you started from, writes the new one, and checks it structurally
before saying so. If a check fails, the original is put back
untouched.</p>

<h2 id="tour-safety">What keeps your files safe</h2>
<ul>
<li>Every save keeps a backup; the last ten are on the Backups tab.</li>
<li>Every saved file is verified before Orca-Accessible-Wrapper reports success;
a failed verification restores the original byte for byte.</li>
<li>If the file changes on disk behind Orca-Accessible-Wrapper's back (the slicer
saved it), saving pauses and a reload button appears.</li>
<li>Orca-Accessible-Wrapper contacts no website and no printer. If you use
Bambuddy and enter its address under Settings, it contacts that address, and
only when you press a button for it.</li>
</ul>

<h2 id="tour-trouble">When something seems off</h2>
<p>Open <strong>Diagnostics</strong> from the top navigation. It lists
what Orca-Accessible-Wrapper did, in order, and the details of any unexpected
error - your file is never changed by an error. When reporting a
problem, say what you pressed, what you heard, what you expected, and
paste the end of that log.</p>

<h2 id="tour-again">Reading this again</h2>
<p><strong>Help and tour</strong> in the top navigation brings this page
back at any time, from anywhere in Orca-Accessible-Wrapper.</p>
{bottom}
"""
    return page("Help and tour", body, msg=msg)


def settings_words(process, filaments, bed_type):
    """What a new project gets, in one line."""
    plates = {value: words for value, words, _t in settings_catalog.BED_TYPES}
    # "Bambu PLA Basic @BBL A1M": the printer is named already.
    names = [name.split(" @")[0] for name in (*filaments, process) if name]
    return ", ".join(names + ([f"build plate: {plates.get(bed_type, bed_type)}"]
                              if bed_type else []))


def render_start(printers, last="", msg=None, server=False, saved=(),
                 defaults=None, name="", model_path="", name_problem=""):
    """The new job: which printer and settings, which model files.

    printers: the user's own; last: the one the last job was for, chosen
    already (as is an only printer). server: server mode, where typed
    paths are the server's. saved: entries of saved_settings; defaults:
    {printer: what OrcaSlicer's defaults are, in words}. name, model_path:
    what was typed before a problem sent the user back here (last is what
    was chosen then); name_problem: what is wrong with the name.
    """
    if printers:
        # One choice, not two: saved settings belong to one printer.
        rows = []
        for printer in printers:
            rows.append((printer, f"{printer}, OrcaSlicer's defaults",
                         (defaults or {}).get(printer, "")))
            rows += [(f"saved:{e['id']}",
                      f"{printer}, your saved settings {e['name']}",
                      settings_words(e["process"], e["filaments"],
                                     e.get("bed_type")))
                     for e in saved if e["printer"] == printer]
        chosen = last
        if len(printers) == 1 and last not in [value for value, *_ in rows]:
            chosen = printers[0]
        radios = "".join(
            '<label class="radio-row"><input type="radio" name="printer" '
            f'value="{esc(value)}"{" checked" if value == chosen else ""} '
            + (f'aria-describedby="settings-{i}" ' if words else "")
            + f"required> {esc(label)}</label>"
            + (f'<p class="hint" id="settings-{i}">{esc(words)}</p>'
               if words else "")
            for i, (value, label, words) in enumerate(rows))
        # The name comes first in the form: the server then knows it before
        # any file arrives. app.js asks about it before it sends files.
        wrong = (' aria-invalid="true" autofocus' if name_problem else "")
        form = f"""
<form method="post" action="/new-job" {_UPLOAD_FORM}
 data-check-name="/api/project-name">
<div class="setting-row">
  <label for="project-name">Project name</label>
  <p class="error" id="project-name-problem">{esc(name_problem)}</p>
  <input type="text" id="project-name" name="project_name" size="40"
   required autocomplete="off" value="{esc(name)}"
   aria-describedby="project-name-problem"{wrong}>
</div>
<fieldset>
  <legend>Which printer and settings is this job for?</legend>
  {radios}
</fieldset>
<p class="hint">To have settings of your own here, open a project that has
them, go to its Printer and presets tab and choose Save these settings
under a name.</p>
{'<p><a href="/saved-settings">Rename or delete saved settings</a></p>'
 if saved else ""}
<p><a href="/printers">Add another printer</a></p>
<h2>The model files</h2>
<p>Give Orca-Accessible-Wrapper your model (one or more STL, STEP or OBJ
files) and it creates the project itself and opens it right here. Several
files go into one project.</p>
<div class="setting-row">
  {_file_field("model-files", "Choose model files on this computer",
               _MODEL_FILES)}
  <label for="model-path">Or type the full path to a model
  file{" on the server" if server else ""}</label>
  <input type="text" id="model-path" name="model_path" size="70"
   value="{esc(model_path)}">
  {browse_button("model-path", "model", "the model file")}
</div>
<button class="primary" id="btn-new-job">Create the project and open
it</button>
</form>"""
    else:
        form = """
<p>You have not chosen a printer yet, and a print job is always for one
printer.</p>
<p><a class="button primary" href="/printers">Choose your printer</a></p>"""
    body = f"""
<h1>Start a new print job</h1>
{form}
<p><a class="button" href="/">Cancel</a></p>
"""
    return page("Start a new print job", body, msg=msg)


def render_files(projects_dir, files, server=False, msg=None):
    """Open-a-project page: list of 3MFs in the folder + a path field.
    server: in server mode one can be uploaded too."""
    if files:
        items = "".join(
            "<li>"
            + _button_form("/open", display, hidden={"path": path})
            + "</li>"
            for path, display in files
        )
        listing = f'<ul class="plain-list">{items}</ul>'
    else:
        listing = "<p>No project files found in the projects folder yet.</p>"

    upload_html = f"""
<h2>Upload a project from this computer</h2>
<p>The project is copied into the projects folder on the server, and that
copy is the one you edit. The file on this computer stays as it is. A
project with the same name is never replaced.</p>
<form method="post" action="/upload-project" {_UPLOAD_FORM}>
  {_file_field("project-file", "Choose a project 3MF file on this computer",
               ".3mf", multiple=False)}
  <button id="btn-upload-project">Upload and open it</button>
</form>""" if server else ""
    where = " on the server" if server else ""
    body = f"""
<h1>Open a project</h1>
<h2>Projects in {esc(str(projects_dir))}</h2>
{listing}{upload_html}
<h2>Open from somewhere else{where}</h2>
<form method="post" action="/open">
  <label for="path">Full path to a project 3MF file{where}</label>
  <input type="text" id="path" name="path" size="70" required>
  {browse_button("path", "project", "the project file")}
  <button>Open this file</button>
</form>
<p><a href="/">Back to home</a></p>
"""
    return page("Open a project", body, msg=msg)


# ------------------------------------------------------------ the editor


def render_diagnostics(entries_text, log_path, msg=None):
    """The diagnostics page - the app's recent activity in plain text.

    One dated line per event, oldest first, so reading top to bottom
    tells the story. Unexpected errors appear here with their technical
    details, ready to paste into a bug report.
    """
    if entries_text.strip():
        log_html = (f'<pre class="diagnostics-log">{esc(entries_text)}'
                    "</pre>")
    else:
        log_html = ("<p>The log is empty - nothing noteworthy has "
                    "happened yet.</p>")
    if step_mesh.load_kernel() is not None:
        step_line = ("STEP files: Orca-Accessible-Wrapper can read them (it turns "
                     "them into a mesh before the slicer's engine "
                     "builds the project).")
    else:
        step_line = ("STEP files: the part that reads them is missing "
                     "from this installation - reinstall Orca-Accessible-Wrapper.")
    body = f"""
<h1>Diagnostics</h1>
<p>A dated record of what Orca-Accessible-Wrapper has done: projects opened, saves,
printer switches, and any problems - including the technical details of
unexpected errors, ready to paste into a bug report. Newest entries are
at the bottom.</p>
<p>The log lives at: {esc(log_path)}</p>
<p>Orca-Accessible-Wrapper version {esc(VERSION + (BUILD and ", " + BUILD))}.</p>
<p>{esc(step_line)}</p>
<h2 id="tab-heading" tabindex="-1">Recent entries</h2>
{log_html}
{_button_form('/diagnostics/clear', 'Empty the log',
              confirm_note='Emptying removes all entries; do this after '
                           'a problem has been reported and fixed.')}
<p><a href="/">Home</a></p>
"""
    return page("Diagnostics", body, msg=msg)


def _tab_nav(active):
    links = []
    for tab_id, name in EDITOR_TABS:
        current = ' aria-current="page"' if tab_id == active else ""
        # The #tab-heading fragment drops focus straight onto the
        # content heading of the next page - no arrowing through the
        # summary and tab list after every tab switch.
        links.append(f'<li><a href="/project/{tab_id}#tab-heading"'
                     f'{current}>{esc(name)}</a></li>')
    return ('<nav aria-label="Project sections"><ul class="tabs">'
            + "".join(links) + "</ul></nav>")


def _bottom_bar(session, return_to="/project/review"):
    """The always-present action bar.

    return_to: where the save action should land afterwards - the page
    the user is currently on, so saving never teleports them elsewhere.
    Stable ids on every control let app.js put focus back on the same
    control after the page reloads.
    """
    n = len(session.pending)
    pending_text = (f"Review changes ({n} waiting)" if n
                    else "Review changes (none waiting)")
    save_note = "" if n else " disabled"
    return f"""
<div class="bottom-bar">
  <a class="button" id="nav-review" href="/project/review">
    {esc(pending_text)}</a>
  <form method="post" action="/project/save" class="inline-form">
    <input type="hidden" name="return_to" value="{esc(return_to)}">
    <button class="primary" id="btn-save-all"{save_note}>Save all
    changes</button>
  </form>
  <a class="button" id="nav-slice" href="/project/slice">Slice</a>
  {_button_form('/project/close', 'Close project')}
</div>"""


def _stale_html(session, active_tab):
    """The changed-on-disk warning, on every editor page while it holds.

    Shown when something else (usually OrcaSlicer) rewrote the 3MF
    after Orca-Accessible-Wrapper read it. Saving and restoring refuse on their own
    while stale; this banner explains why and offers the way forward.
    The reload lands back on the same tab.
    """
    if not session.is_stale():
        return ""
    n = len(session.pending)
    dropped = (f" Reloading discards your {n} staged "
               f"change{'s' if n != 1 else ''}, which describe the "
               "older version." if n else "")
    return (
        '<div class="unsaved-note"><p>Warning: the project file was '
        f"changed outside Orca-Accessible-Wrapper - probably saved from "
        "OrcaSlicer. The values shown here are the older "
        "version, and saving is paused so the newer file cannot be "
        f"overwritten by accident.{esc(dropped)}</p>"
        + _button_form("/project/reload", "Reload the file from disk",
                       hidden={"return_to": f"/project/{active_tab}"})
        + "</div>")


def _structure_html(session):
    """The load-time project notes, visible on every editor page.

    These are the sanity-check findings from opening the file (extra
    plates, unreadable objects, missing metadata) - static per load.
    """
    return "".join(f'<p class="unsaved-note">{esc(n)}</p>'
                   for n in getattr(session, "structure_notes", []))


def _editor_page(session, active_tab, inner, msg=None, wide=False,
                 scripts=()):
    summary = "".join(f"<li>{esc(line)}</li>" for line in session.summary())
    unsaved = ""
    if session.pending:
        n = len(session.pending)
        plural = "s" if n != 1 else ""
        unsaved = (f'<p class="unsaved-note">{n} change{plural} staged and '
                   "not saved yet - use Review changes below.</p>")
    tab_name = dict(EDITOR_TABS).get(active_tab, "Review changes")
    # The h2 right above the content lets a screen-reader user jump
    # straight past the summary and tab list with one press of the
    # heading key, instead of arrowing through them on every page.
    body = f"""
<h1>Editing {esc(session.path.name)} - {esc(tab_name)}</h1>
<ul class="summary">{summary}</ul>
{unsaved}
{_tab_nav(active_tab)}
<section class="tab-content">
<h2 id="tab-heading" tabindex="-1">{esc(tab_name)}</h2>
<p class="tab-help"><a href="/tour#tab-{esc(active_tab)}">What the {esc(tab_name)} tab is for</a></p>
{_stale_html(session, active_tab)}
{_structure_html(session)}
{inner}
</section>
{_bottom_bar(session, return_to=f"/project/{active_tab}")}
"""
    return page(f"{tab_name} - {session.path.name}", body,
                msg=msg, project=session.path.name, wide=wide,
                scripts=scripts)


# A longer explanation is not read out with its field: it stands above the
# field, or on the setting's own page.
SHORT_HELP = 300


def _paragraphs(text):
    return "".join(
        "<p>" + "<br>".join(esc(line.strip()) for line in part.split("\n"))
        + "</p>" for part in text.split("\n\n") if part.strip())


def _first_sentences(text):
    """The beginning of a long text, up to the end of a sentence."""
    text = " ".join(text.split())
    if len(text) <= SHORT_HELP:
        return text
    end = max(text.rfind(mark, 0, SHORT_HELP) for mark in (". ", ": ", "; "))
    if end > 0:
        return text[:end].rstrip(".:;") + "."
    return text[:text.rfind(" ", 0, SHORT_HELP)] + " ..."


def _control_html(key, value, control, options, field_name=None,
                  described_by=None):
    """One accessible form control for a setting's current value."""
    name = field_name or key
    described = f' aria-describedby="{described_by}"' if described_by else ""
    if control == "checkbox":
        checked = " checked" if str(value) == "1" else ""
        # The hidden marker lets the server see unchecked boxes too.
        return (f'<input type="hidden" name="__present" value="{esc(name)}">'
                f'<input type="checkbox" id="f-{esc(name)}" '
                f'name="{esc(name)}" value="1"{checked}{described}>')
    if control == "select":
        opts = list(options or [])
        if not any(v == str(value) for v, _ in opts):
            meaning = settings_catalog.foreign_value_words(key, value, opts)
            opts.insert(0, (str(value), f"Current value: {value}"
                            + (f" - {meaning}" if meaning else "")))
        rendered = "".join(
            f'<option value="{esc(v)}"'
            + (" selected" if v == str(value) else "")
            + f">{esc(text)}</option>"
            for v, text in opts
        )
        return (f'<select id="f-{esc(name)}" name="{esc(name)}"{described}>'
                f"{rendered}</select>")
    # "number" and "text" both render as text inputs: slicer values are
    # strings with formats like "15%" that a strict number input would
    # reject. inputmode still brings up the right keyboard where relevant.
    inputmode = ' inputmode="decimal"' if control == "number" else ""
    return (f'<input type="text" id="f-{esc(name)}" name="{esc(name)}" '
            f'value="{esc(str(value))}" size="20"{inputmode}{described}>')


def _bed_type_row(session):
    """The build plate type chooser at the top of the Adhesion tab:
    only the plate types this slicer's engine is verified to honour,
    each with the bed temperature every filament gets on it. Empty
    when the project has no such choice."""
    choices = (session.bed_type_choices()
               if hasattr(session, "bed_type_choices") else [])
    if not choices:
        return ""
    key = session.BED_TYPE_KEY
    value = str(session.effective_setting(key))
    opts = []
    if not any(v == value for v, _w, _t in choices):
        opts.append(f'<option value="" selected>Current: {esc(value)} '
                    "(keep it)</option>")
    for v, words, temps in choices:
        sel = " selected" if v == value else ""
        opts.append(f'<option value="{esc(v)}"{sel}>{esc(words)} - bed '
                    f"{esc(session.bed_temperature_words(temps))}"
                    "</option>")
    staged = any(c["kind"] == "setting" and c["key"] == key
                 for c in session.pending)
    staged_note = (' <span class="staged">changed, not saved yet</span>'
                   if staged else "")
    return f"""
<div class="setting-row">
  <label for="f-bed_type">Build plate type{staged_note}</label>
  <p class="hint" id="h-bed_type">The plate you print on. The bed
     temperature follows from it: each filament has its own temperature
     for each plate type, read out in the list. Choose the plate that
     is on the printer.
     <span class="raw-key">Setting key: {esc(key)}</span></p>
  <select id="f-bed_type" name="bed_type" aria-describedby="h-bed_type">
    {"".join(opts)}
  </select>
</div>"""


def render_curated_tab(session, tab_id, entries, msg=None):
    """A tab of print settings: a form of the curated ones, then links to
    the rest."""
    rows = []
    for key, label, help_text, unit, control, options in entries:
        if key not in session.settings:
            continue  # different printer/profile: skip missing keys quietly
        value = session.effective_setting(key)
        varies = False
        if isinstance(value, list):
            # A uniform list edits as one value; a list whose entries
            # genuinely differ (per nozzle variant) must NOT be flattened
            # by a single field - it links to the per-value editor.
            varies = bool(value) and any(v != value[0] for v in value)
            value = value[0] if value else ""
        if control == "checkbox":
            # Not when it holds something else than on or off.
            control, options = session.catalog.control_for(key, value)
        unit_text = f" ({unit})" if unit else ""
        staged = any(c["kind"] == "setting" and c["key"] == key
                     for c in session.pending)
        staged_note = (' <span class="staged">changed, not saved yet</span>'
                       if staged else "")
        if varies:
            widget = (f'<a href="/project/setting/{esc(key)}">Values differ '
                      f"per nozzle variant - open the detailed editor</a>")
            label_attr = ""   # no single control for the label to point at
        else:
            widget = _control_html(key, value, control, options,
                                   described_by=f"h-{key}")
            label_attr = f' for="f-{esc(key)}"'
        rows.append(f"""
<div class="setting-row">
  <label{label_attr}>{esc(label)}{esc(unit_text)}{staged_note}</label>
  <p class="hint" id="h-{esc(key)}">{esc(help_text)}
     <span class="raw-key">Setting key: {esc(key)}</span></p>
  {widget}
</div>""")
    if tab_id == "adhesion":
        rows.insert(0, _bed_type_row(session))
    form = f"""
<form method="post" action="/project/{tab_id}">
  {''.join(rows)}
  <button class="primary" id="btn-apply-{esc(tab_id)}">Apply changes on
  this tab</button>
  <p class="hint">Applying stages your edits for review; nothing is
  written to the file until you press Save all changes.</p>
</form>""" if rows else ""
    if tab_id == "multimaterial":
        form += _flushing_link(session)
    inner = f"""{form}
{_more_settings(session, tab_id)}"""
    return _editor_page(session, tab_id, inner, msg=msg)


def _flushing_link(session):
    """The way to the flushing and prime tower page, if there is one."""
    if session.catalog.FLUSH_MATRIX_KEY not in session.settings:
        return ""
    return ('<h3>Flushing and prime tower</h3>'
            '<p><a class="button" href="/project/flushing">Flushing '
            "volumes and prime tower - how much is purged at each "
            "filament change, and where the waste goes</a></p>")


def _more_settings(session, tab_id):
    """Every remaining setting of this tab's topic, as edit-page links.

    The fields above are the curated, plain-language selection; this
    section guarantees the tab still shows EVERYTHING that belongs to
    its topic, so no setting hides behind the curation.
    """
    tab_name = dict(EDITOR_TABS).get(tab_id, tab_id)
    keys = [
        key for key in sorted(session.settings)
        if key not in session.catalog.CURATED_KEYS
        and session.scope_of(key) == "process"
        and session.catalog.tab_for(key) == tab_id
    ]
    if not keys:
        return ""
    groups = "".join(
        f"<h4>{esc(group or 'Not shown in OrcaSlicer')} ({len(members)})</h4>"
        '<ul class="plain-list">'
        + "".join(_setting_link(session, key) for key in members) + "</ul>"
        for group, members in session.catalog.by_group(keys))
    return f"""
<h3>All other {esc(tab_name)} settings ({len(keys)})</h3>
<p class="hint">Everything else on this tab, under the headings
OrcaSlicer uses. Each opens its own edit page.</p>
{groups}"""


def _object_filament_html(session):
    """The "print this object with filament N" control.

    This is THE answer to "print my model with filament 3" - the
    numbers are the project's filament list, NOT the AMS slots: the
    printer decides at print time which AMS slot feeds each filament
    (a user's only filament, in AMS Lite slot 3, read as "slot 1"
    here - 2026-11). They line up only after syncing AMS in the
    slicer. Shared by the
    Filaments and Printer-and-presets tabs (both forms post the same
    ext__ fields), so the choice is at hand wherever filaments are on
    screen.
    """
    names = session.filament_names()
    _mode, fmap = session.filament_map()
    objs = session.effective_objects()    # staged choices shown
    if not objs:
        return ""
    rows = []
    for o in objs:
        opts = "".join(
            f'<option value="{i + 1}"'
            + (" selected" if str(i + 1) == (o["extruder"] or "") else "")
            + f">Filament {i + 1} - {esc(names[i] if i < len(names) else '')}"
              "</option>"
            for i in range(max(len(names), len(fmap) or 1))
        )
        rows.append(f"""
<div class="setting-row">
  <label for="f-ext__{esc(o['id'])}">Print {esc(o['name'])} with
  filament</label>
  <select id="f-ext__{esc(o['id'])}" name="ext__{esc(o['id'])}">{opts}</select>
</div>""")
    return ("<h3>Which filament prints each object</h3>"
            "<p class='hint'>Filament numbers are the project's own "
            "filament list, not the AMS slots. Which AMS slot feeds "
            "each filament is decided when the print is started, not "
            "here. "
            "After syncing AMS in the slicer the list follows the AMS "
            "order, so filament 3 here is then AMS slot 3.</p>"
            + "".join(rows))


def _number_or_text(value):
    """A number field only for values that ARE numbers - a filament
    type ("PLA") or colour ("#FF8000") needs a text field, or the browser refuses the value."""
    try:
        float(str(value).strip().rstrip("%"))
        return "number" if not str(value).strip().endswith("%") else "text"
    except ValueError:
        return "text"


def render_filaments_tab(session, msg=None):
    """Filaments: per-filament values, nozzle map, per-object filament."""
    names = session.filament_names()
    sections = []

    # Per-filament list settings, ONE labelled field per filament.
    # Two shapes exist: one value per filament (length n), or one block
    # of k values per filament (length k*n - e.g. the H2C keeps three
    # nozzle-variant values per filament). For blocks we show one field
    # per filament and write the whole block, which is what the Studio
    # GUI's single per-filament field does too.
    n = session.filament_count()
    for key, label, help_text, unit in session.catalog.FILAMENTS:
        values = session.effective_setting(key)
        if not isinstance(values, list) or n == 0 or len(values) % n != 0:
            continue
        k = len(values) // n
        fields = []
        for i in range(n):
            block = values[i * k:(i + 1) * k]
            shown = block[0]
            varies = ("" if all(v == block[0] for v in block) else
                      f" (currently varies by nozzle variant: "
                      f"{', '.join(block)})")
            who = names[i] if i < len(names) else f"filament {i + 1}"
            fields.append(f"""
<div class="setting-row">
  <label for="f-{esc(key)}__{i}">{esc(label)} for filament {i + 1} of
  {n} - {esc(who)}{(' (' + esc(unit) + ')') if unit else ''}{esc(varies)}</label>
  {_control_html(key, shown, _number_or_text(shown), None,
                 field_name=f"{key}__{i}")}
</div>""")
        sections.append(f"<h3>{esc(label)}</h3><p class='hint'>"
                        f"{esc(help_text)} Setting key: {esc(key)}</p>"
                        + "".join(fields))

    # Filament-to-nozzle maps (dual-nozzle printers), one per plate.
    plates = session.plates()
    multi_plate = len(plates) > 1
    map_sections = []
    for plate_entry in (plates or [{"id": None, "name": ""}]):
        pid = plate_entry["id"]
        mode, fmap = session.filament_map(pid)
        if not fmap:
            continue
        staged = next((c for c in session.pending
                       if c["kind"] == "filament_map"
                       and c.get("plate_id") == pid), None)
        shown_map = staged["new"] if staged else fmap
        prefix = f"map__{pid}__" if multi_plate else "map__"
        rows = []
        for i, v in enumerate(shown_map):
            who = names[i] if i < len(names) else f"Filament {i + 1}"
            left = " checked" if v == "1" else ""
            right = " checked" if v == "2" else ""
            rows.append(f"""
<fieldset class="map-row">
  <legend>Filament {i + 1} - {esc(who)}</legend>
  <label class="radio-row"><input type="radio" name="{prefix}{i}"
    value="1"{left}> Left nozzle</label>
  <label class="radio-row"><input type="radio" name="{prefix}{i}"
    value="2"{right}> Right nozzle</label>
</fieldset>""")
        title = ("Which nozzle prints each filament"
                 + (f" on plate {esc(pid)}" if multi_plate else ""))
        map_sections.append(f"""
<h3>{title}</h3>
<p class="hint">Current mapping mode: {esc(mode or 'unknown')}. Saving a
change here always sets the mode to Manual - the only mode
OrcaSlicer
reliably respects.</p>
{''.join(rows)}""")
    map_html = "".join(map_sections)

    # Which project filament each object uses - the shared chooser,
    # at the very top of the tab.
    obj_html = _object_filament_html(session)

    # Everything filament-scoped that the curated fields above miss.
    more_keys = [
        key for key in sorted(session.settings)
        if key not in session.catalog.CURATED_KEYS
        and session.scope_of(key) == "filament"
    ]
    more_html = ""
    if more_keys:
        rows = "".join(_setting_link(session, key) for key in more_keys)
        more_html = f"""
<h3>All other filament settings ({len(more_keys)})</h3>
<p class="hint">Everything else about material behaviour. Each opens its
own edit page with one field per filament.</p>
<ul class="plain-list">{rows}</ul>"""

    inner = f"""
<form method="post" action="/project/filaments">
  {obj_html}
  {''.join(sections)}
  {map_html}
  <button class="primary" id="btn-apply-filaments">Apply changes on this
  tab</button>
  <p class="hint">Applying stages your edits for review; nothing is
  written until you press Save all changes.</p>
</form>
{_flushing_link(session)}
{more_html}"""
    return _editor_page(session, "filaments", inner, msg=msg)


def render_flushing_page(session, msg=None):
    """Flushing volumes and prime tower - the friendly matrix editor.

    flush_volumes_matrix holds one N x N grid of purge volumes PER
    EXTRUDER, flattened (N = project filaments): the value at row i,
    column j is how much is flushed when changing FROM filament i TO
    filament j. The diagonal is always 0 and is not editable. Verified
    against the committed H2C test project (2 extruders x 4 x 4 = 32).
    """
    names = session.filament_names()
    n = session.filament_count()
    matrix = session.effective_setting(session.catalog.FLUSH_MATRIX_KEY)
    title = "Flushing and prime tower"

    legend_html = ""
    grid_fields = []
    if not isinstance(matrix, list) or not n or len(matrix) % (n * n):
        legend_html = (
            "<p>The flushing table in this project has an unexpected "
            "shape, so the friendly editor stays out of the way. The raw "
            f'value is editable on <a href="/project/setting/'
            f'{esc(session.catalog.FLUSH_MATRIX_KEY)}">its own page</a>.</p>')
        extruders = 0
    else:
        extruders = len(matrix) // (n * n)
        who = "".join(
            f"<li>Filament {i + 1}: "
            f"{esc(names[i] if i < len(names) else '(unnamed)')}</li>"
            for i in range(n))
        legend_html = f"<ul class='plain-list'>{who}</ul>"
        if n == 1:
            legend_html += ("<p>This project uses a single filament, so "
                            "there are no filament changes to flush.</p>")
        for e in range(extruders):
            if extruders > 1:
                # Extruder order matches the filament map: 1 = left.
                side = "left" if e == 0 else "right"
                grid_fields.append(f"<h3>Nozzle {e + 1} ({side})</h3>")
            for i in range(n):
                for j in range(n):
                    if i == j:
                        continue
                    v = matrix[e * n * n + i * n + j]
                    fid = f"flush__{e}_{i}_{j}"
                    grid_fields.append(f"""
<div class="setting-row">
  <label for="f-{fid}">From filament {i + 1} to filament {j + 1}
  (cubic mm)</label>
  {_control_html(session.catalog.FLUSH_MATRIX_KEY, v, "number", None, field_name=fid)}
</div>""")

    multiplier = session.effective_setting(session.catalog.FLUSH_MULTIPLIER_KEY)
    mult_html = ""
    if isinstance(multiplier, list) and multiplier:
        fields = []
        for e, v in enumerate(multiplier):
            side = ("" if len(multiplier) == 1 else
                    (" (left)" if e == 0 else " (right)"))
            fid = f"flushmult__{e}"
            fields.append(f"""
<div class="setting-row">
  <label for="f-{fid}">Flush multiplier, nozzle {e + 1}{side}</label>
  {_control_html(session.catalog.FLUSH_MULTIPLIER_KEY, v, "number", None,
                 field_name=fid)}
</div>""")
        mult_html = ("<h3>Flush multiplier</h3><p class='hint'>Scales "
                     "every volume in the table above. 1 is neutral; "
                     "lower saves material but risks colour bleed.</p>"
                     + "".join(fields))

    def staged_note(key):
        staged = any(c["kind"] == "setting" and c["key"] == key
                     for c in session.pending)
        return (' <span class="staged">changed, not saved yet</span>'
                if staged else "")

    toggles = []
    for key, label, help_text in session.catalog.FLUSH_TOGGLES:
        if key not in session.settings:
            continue
        value = session.effective_setting(key)
        toggles.append(f"""
<div class="setting-row">
  <label for="f-{esc(key)}">{esc(label)}{staged_note(key)}</label>
  <p class="hint" id="h-{esc(key)}">{esc(help_text)}
     <span class="raw-key">Setting key: {esc(key)}</span></p>
  {_control_html(key, value, "checkbox", None, described_by=f"h-{key}")}
</div>""")
    toggles_html = ("<h3>Where the waste goes</h3>" + "".join(toggles)
                    if toggles else "")

    prime_rows = []
    for key, label, help_text, unit, control, options in session.catalog.PRIME_TOWER:
        if key not in session.settings:
            continue
        value = session.effective_setting(key)
        if isinstance(value, list):
            value = value[0] if value else ""
        unit_text = f" ({unit})" if unit else ""
        prime_rows.append(f"""
<div class="setting-row">
  <label for="f-{esc(key)}">{esc(label)}{esc(unit_text)}{staged_note(key)}</label>
  <p class="hint" id="h-{esc(key)}">{esc(help_text)}
     <span class="raw-key">Setting key: {esc(key)}</span></p>
  {_control_html(key, value, control, options, described_by=f"h-{key}")}
</div>""")
    prime_html = ("<h3>Prime tower</h3>" + "".join(prime_rows)
                  if prime_rows else "")

    staged_grid_note = ""
    if staged_note(session.catalog.FLUSH_MATRIX_KEY) or staged_note(session.catalog.FLUSH_MULTIPLIER_KEY):
        staged_grid_note = ('<p class="unsaved-note">The flushing values '
                            "below include staged changes, not saved "
                            "yet.</p>")

    body = f"""
<h1>{esc(title)}</h1>
<p>When the printer changes filament, it purges the old colour before
the new one prints cleanly. This page controls how much is purged for
each change, and what the waste is used for.</p>
{legend_html}
{staged_grid_note}
<form method="post" action="/project/flushing">
  {''.join(grid_fields)}
  {mult_html}
  {toggles_html}
  {prime_html}
  <button class="primary" id="btn-apply-flushing">Apply changes on this
  page</button>
  <p class="hint">Applying stages your edits for review; nothing is
  written until you press Save all changes.</p>
</form>
<p><a href="/project/filaments">Back to the Filaments tab</a></p>
{_bottom_bar(session, return_to="/project/flushing")}
"""
    return page(title, body, msg=msg, project=session.path.name)


def render_limits_page():
    """The honest-limits page: what Orca-Accessible-Wrapper cannot edit, and the way
    around each limit. Linked from Home; needs no open project."""
    body = """
<h1>What Orca-Accessible-Wrapper cannot edit - and what to do instead</h1>
<p>Orca-Accessible-Wrapper works on the text inside a saved project file. A few
things in an OrcaSlicer project are not stored as text, so no text
tool - Orca-Accessible-Wrapper included - can edit them. This page lists them
honestly, each with its practical workaround.</p>

<h2>Painted-on supports, seams and colours</h2>
<p>Painting tools store their strokes as per-triangle data on the
mesh itself. There is no text to edit. Workarounds: the per-object
settings page and the Support tab cover almost everything support
painting is used for; the seam position setting chooses nearest,
aligned, back or random without painting.</p>

<h2>Projects saved by Bambu Studio</h2>
<p>OrcaSlicer refuses project files saved by a newer Bambu Studio ("file
version not supported"), and a Bambu Studio 2.8 project can carry values
OrcaSlicer does not know. Start the job here from its model file
instead.</p>

<h2>Which plate gets sliced</h2>
<p>A multi-plate project does not record a chosen plate in the file;
the Slice page asks which one to slice.</p>

<h2>Shapes themselves</h2>
<p>Orca-Accessible-Wrapper moves, rotates, scales and arranges objects, but it
does not sculpt or repair meshes. Model fixing belongs in the design
tool that made the model.</p>
<p><a href="/">Back to Home</a></p>
"""
    return page("What Orca-Accessible-Wrapper cannot edit", body)


def _preset_select(field_id, label_text, current, options, hint=None):
    """A labelled dropdown of preset names, current value always present."""
    opts = list(options)
    if current and current not in opts:
        opts.insert(0, current)
    rendered = "".join(
        f'<option value="{esc(name)}"'
        + (" selected" if name == current else "")
        + f">{esc(name)}</option>"
        for name in opts
    )
    hint_html = f'<p class="hint">{esc(hint)}</p>' if hint else ""
    return f"""
<div class="setting-row">
  <label for="{esc(field_id)}">{esc(label_text)}</label>
  {hint_html}
  <select id="{esc(field_id)}" name="{esc(field_id)}">{rendered}</select>
</div>"""


def _search_form(action, field_name, label_text, value):
    """A small GET form that re-renders the page with search results."""
    return f"""
<form method="get" action="{esc(action)}">
  <p><label for="{esc(field_name)}">{esc(label_text)}</label><br>
  <input type="text" id="{esc(field_name)}" name="{esc(field_name)}"
         value="{esc(value)}">
  <button>Search</button></p>
</form>"""


def render_presets_tab(session, view, msg=None):
    """Printer and presets: switch printer, print profile, and each
    filament preset - showing the user's OWN short lists, with search
    for the rare new preset (the full library lists were overwhelming -
    Edis, 2026-08-26).

    view: {"process": [...],
           "filament_options": [...], "filament_matches": None | [...],
           "filament_search": "",
           "machine_options": [...], "machine_matches": None | [...],
           "printer_search": ""}
    Options are the presets in this project plus everything the user has
    used before; matches (when a search ran) are appended to the selects.
    """
    names = session.filament_names()
    n = session.filament_count()

    # Show staged preset switches as the current choice right away,
    # marked as not saved yet - the tab must never look like a choice
    # did nothing.
    def with_staged(saved, scope, filament_index=None):
        staged = session.staged_preset(scope, filament_index)
        if staged and staged != saved:
            return staged, f"{staged} (staged, not saved)"
        return saved, saved

    printer, printer_shown = with_staged(
        session.settings.get("printer_settings_id", "(unknown)"), "machine")
    process, process_shown = with_staged(
        session.settings.get("print_settings_id", "(unknown)"), "process")
    saved_fil_ids = session.settings.get("filament_settings_id") or []
    fil_ids, fil_shown = [], []
    for i in range(n):
        saved = saved_fil_ids[i] if i < len(saved_fil_ids) else ""
        current, shown = with_staged(saved, "filament", i)
        fil_ids.append(current)
        fil_shown.append(shown)

    fil_opts = list(view.get("filament_options", []))
    for m in view.get("filament_matches") or []:
        if m not in fil_opts:
            fil_opts.append(m)
    mach_opts = list(view.get("machine_options", []))
    for m in view.get("machine_matches") or []:
        if m not in mach_opts:
            mach_opts.append(m)

    def result_note(matches, search, what):
        if matches is None:
            return ""
        if matches:
            return (f"<p>{len(matches)} {what} preset(s) matching "
                    f"{esc(search)} were added to the lists below.</p>")
        return f"<p>No {what} preset matched {esc(search)}.</p>"

    filament_selects = "".join(
        _preset_select(
            f"filament_preset__{i}",
            f"Filament {i + 1} of {n} - currently "
            f"{fil_shown[i] or '(none)'}",
            fil_ids[i],
            fil_opts,
        )
        for i in range(n)
    )

    library_note = ""
    if not view.get("process") and not fil_opts:
        library_note = ("<p class='hint'>OrcaSlicer's preset library was "
                        "not found next to its program, "
                        "so only the current presets are shown. Check the "
                        "program path on the Settings page.</p>")

    inner = f"""
<p>These are the same presets OrcaSlicer offers for this printer - its
own library plus any presets you saved yourself in it. Picking one here
stages the switch; save to make it real. Any individually changed
settings of that scope are reset to the new preset's values, exactly as
in the slicer.</p>
<p class="hint">The filament and printer lists show the ones in this
project plus those you have used before. Anything else in OrcaSlicer's
library is found with the search fields, and joins your lists once
used.</p>
{library_note}
<form method="post" action="/project/presets">
  <h3>Print profile</h3>
  {_preset_select("process_preset",
                  f"Print profile - currently {process_shown}",
                  process, view.get("process", []),
                  hint="Layer height, speeds and quality as one package, "
                       "e.g. 0.20mm Standard.")}
  <h3>Filaments</h3>
  {result_note(view.get("filament_matches"),
               view.get("filament_search", ""), "filament")}
  {filament_selects}
  {_object_filament_html(session)}
  <h3>Printer</h3>
  {result_note(view.get("machine_matches"),
               view.get("printer_search", ""), "printer")}
  {_preset_select("machine_preset",
                  f"Printer - currently {printer_shown}",
                  printer, mach_opts,
                  hint="Changing the printer is a big move: profiles and "
                       "filament compatibility follow it. Usually the "
                       "printer chosen in the slicer is already right.")}
  <button class="primary" id="btn-apply-presets">Apply changes on this
  tab</button>
  <p class="hint">Applying stages your choices for review; nothing is
  written until you press Save all changes.</p>
</form>
<h3>Your saved settings</h3>
{_use_settings_html(view.get("saved"))}
<p>Keep the settings of this project under a name, to start other projects
with them.</p>
<p><a class="button" id="save-settings" href="/project/save-settings">Save
these settings under a name</a></p>
<h3>Find more presets</h3>
{_search_form("/project/presets", "filament_search",
              "Search the full filament preset list", "")}
{_search_form("/project/presets", "printer_search",
              "Search the full printer list", "")}"""
    return _editor_page(session, "presets", inner, msg=msg)


def _own_settings_html(session):
    """The objects with settings of their own and which these are, or ""."""
    label = session.catalog.label_for
    rows = "".join(
        f"<li>{esc(o['name'])}: "
        + esc(", ".join(label(key) for key in overrides)) + "</li>"
        for o in session.objects()
        if (overrides := session.effective_object_overrides(o["id"])))
    return f"<ul>{rows}</ul>" if rows else ""


def _use_settings_html(saved):
    """The saved settings for this project's printer, to use here."""
    if not saved:
        return ""
    rows = "".join(
        '<label class="radio-row"><input type="radio" name="saved" '
        f'value="{esc(e["id"])}" aria-describedby="saved-{i}" required> '
        f'{esc(e["name"])}</label><p class="hint" id="saved-{i}">'
        + esc(settings_words(e["process"], e["filaments"], e.get("bed_type")))
        + "</p>" for i, e in enumerate(saved))
    return f"""
<form method="post" action="/project/use-settings">
<fieldset>
  <legend>Which saved settings should this project use?</legend>
  {rows}
</fieldset>
<p class="hint">They replace all print settings of this project. Objects keep
settings of their own. You see every change on the Review page before anything
is saved.</p>
<button id="btn-use-settings">Use these settings in this project</button>
</form>
<p><a href="/saved-settings">Rename or delete saved settings</a></p>"""


def render_saved_settings(saved, msg=None):
    """Every entry, by printer, each leading to its own page."""
    printers = sorted({e["printer"] for e in saved})
    lists = "".join(
        f"<h2>{esc(printer)}</h2><ul>" + "".join(
            f'<li><a href="/saved-settings/{esc(e["id"])}">{esc(e["name"])}'
            "</a>: " + esc(settings_words(
                e["process"], e["filaments"], e.get("bed_type"))) + "</li>"
            for e in saved if e["printer"] == printer) + "</ul>"
        for printer in printers)
    body = f"""
<h1>Your saved settings</h1>
{"<p>Choose one to rename or delete it.</p>" if saved
 else "<p>You have no saved settings.</p>"}
{lists}
<p class="hint">To save settings, or to replace saved ones, open a project
that has them, go to its Printer and presets tab and choose Save these
settings under a name. To replace saved ones, type their name.</p>
<p><a class="button" href="/start">Start a new print job</a></p>"""
    return page("Your saved settings", body, msg=msg)


def render_saved_entry(entry, msg=None):
    name, link = esc(entry["name"]), f"/saved-settings/{esc(entry['id'])}"
    body = f"""
<h1>Saved settings: {name}</h1>
<p>For {esc(entry["printer"])}: {esc(settings_words(
    entry["process"], entry["filaments"], entry.get("bed_type")))}</p>
<h2>Rename</h2>
<form method="post" action="{link}">
  <div class="setting-row">
    <label for="settings-name">New name</label>
    <input type="text" id="settings-name" name="name" size="40" required
     value="{name}">
  </div>
  <button id="btn-rename" name="action" value="rename">Rename</button>
</form>
<h2>Delete</h2>
<p>Projects made with these settings do not change. Deleting cannot be
undone.</p>
{_button_form(link, f"Delete {entry['name']}", hidden={"action": "delete"})}
<p><a class="button" href="/saved-settings">Back to your saved
settings</a></p>"""
    return page(f"Saved settings: {entry['name']}", body, msg=msg)


def render_save_settings(session, entry, name="", exists=False, msg=None):
    """Saving a project's settings under a name: what is kept, what is not.

    entry: saved_settings.capture; exists: the name is taken, so the button
    replaces those settings."""
    label = session.catalog.label_for
    changes = "".join(
        f"<li>{esc(label(key))}: "
        + esc(", ".join(value) if isinstance(value, list) else str(value))
        + "</li>" for key, value in entry["changes"].items()
        if len(str(value)) <= 200) + "".join(
        f"<li>{esc(label(key))}</li>"
        for key, value in entry["changes"].items() if len(str(value)) > 200)
    count = len(entry["changes"])
    kept = (f"<p>And the {count} setting{'s' if count != 1 else ''} that "
            f"differ{'s' if count == 1 else ''} from these:</p>"
            f"<ul>{changes}</ul>" if count else
            "<p>No setting differs from these.</p>")
    own = _own_settings_html(session)
    not_kept = f"""
<h2>What is not kept</h2>
<p>These objects have settings of their own. They stay in this project, but
they are not part of the saved settings:</p>
{own}
<h2>Name</h2>""" if own else ""
    replace = ('<input type="hidden" name="replace" '
               f'value="{esc(name)}">' if exists else "")
    warning = (f"<p>You already have saved settings called {esc(name)} for "
               "this printer. Replace them, or type another name. Projects "
               "made with them do not change.</p>" if exists else "")
    body = f"""
<h1>Save these settings under a name</h1>
<p>The Start page then offers them for new projects. This project does not
change.</p>
{not_kept}
<form method="post" action="/project/save-settings">
  {warning}
  <div class="setting-row">
    <label for="settings-name">Name for the settings</label>
    <input type="text" id="settings-name" name="name" size="40" required
     value="{esc(name)}">
  </div>
  {replace}
  <button class="primary" id="btn-save-settings">{
      "Replace the saved settings" if exists
      else "Save the settings"}</button>
</form>
<p><a class="button" href="/project/presets">Cancel</a></p>
<h2>What is kept</h2>
<ul>
<li>Printer: {esc(entry["printer"])}</li>
<li>Print profile: {esc(entry["process"])}</li>
{"".join(f"<li>Filament {i + 1}: {esc(f)}</li>"
         for i, f in enumerate(entry["filaments"]))}
<li>Build plate: {esc(settings_words("", [], entry["bed_type"])
                      .removeprefix("build plate: ") or "not set")}</li>
</ul>
{kept}
"""
    return page("Save these settings", body, msg=msg,
                project=session.path.name)


def render_unit_question(session, key, return_to, msg=None):
    """Bambu Studio's mm-or-% validation dialog, as an accessible page.

    Mirrors "Parameter validation: <key>" exactly (screenshot
    2026-08-26): "Is it N% or N mm? YES for N%, NO for N mm."
    """
    conflict = session.unit_conflict()
    if not conflict or conflict["key"] != key:
        return page("Parameter validation",
                    "<h1>Parameter validation</h1><p>Nothing to clear "
                    f"up - the value is unambiguous.</p><p><a "
                    f"href='{esc(return_to)}'>Back to the editor</a></p>")
    v = conflict["value"]
    body = f"""
<h1>Parameter validation: {esc(session.catalog.label_for(key))}</h1>
<p>Is it {esc(v)}% or {esc(v)} mm?<br>
YES for {esc(v)}%, NO for {esc(v)} mm.</p>
<form method="post" action="/project/unit-answer">
  <input type="hidden" name="key" value="{esc(key)}">
  <input type="hidden" name="return_to" value="{esc(return_to)}">
  <p><button class="primary" name="answer" value="yes" autofocus>
    Yes - it is {esc(v)} percent</button></p>
  <p><button name="answer" value="no">
    No - it is {esc(v)} millimetres</button></p>
</form>
<p class="hint">This is the same question
OrcaSlicer asks when a
large plain number lands in a field that takes millimetres or a
percentage. Your answer is staged like any other change.</p>
"""
    return page("Parameter validation - " + session.path.name, body,
                msg=msg, project=session.path.name)


def placement_anchor(session, o):
    """The item anchor (translation X, Y) of an object as it will be
    once the staged changes are saved - a staged tilt or stretch moves
    the anchor to keep the object's centre where it is. Falls back to
    a staged move, then to the file's own position."""
    nums = session.effective_item_nums(o["id"], shift=False)
    if nums:
        return nums[9], nums[10]
    staged = next((c for c in session.pending
                   if c["kind"] == "move" and c["objectid"] == o["id"]),
                  None)
    return staged["new"] if staged else (o["x"], o["y"])


def _axis_size_html(session, o):
    """The width, depth and height fields of one object (millimetres
    or a percentage), with the keep-proportions box. Empty when the
    mesh cannot be read - the percent field still works then."""
    size = session.object_size(o["id"])
    if not size:
        return ""
    oid = esc(o["id"])
    rows = []
    for axis, word, value in zip("xyz", ("Width (X)", "Depth (Y)",
                                         "Height (Z)"), size):
        shown = f"{value:.2f}"
        rows.append(f"""
  <div class="setting-row">
    <label for="f-size{axis}__{oid}">{word} in millimetres (now
    {shown} mm; type millimetres, or a percentage such as 150%)</label>
    <input type="text" inputmode="decimal" id="f-size{axis}__{oid}"
           name="size{axis}__{oid}" value="{shown}" size="10">
    <input type="hidden" name="basesize{axis}__{oid}" value="{shown}">
  </div>""")
    return f"""
  <p>Size along the plate's directions, as the object lies now:
  {size[0]:.1f} mm wide, {size[1]:.1f} mm deep and {size[2]:.1f} mm
  high. A changed width, depth or height changes only that direction,
  unless you tick keep proportions.</p>
  {''.join(rows)}
  <label class="radio-row"><input type="checkbox"
    name="keepprop__{oid}" value="1"> Keep proportions: a changed
    width, depth or height scales the whole object</label>"""


def render_placement_tab(session, msg=None, server=False):
    """Placement: object positions in words plus editable X/Y fields.

    Multi-plate projects group the objects under one heading per
    plate, with positions in that PLATE's own coordinates (X 0 to
    width, front-left corner is 0,0) - the numbers a person actually
    thinks in. A move-to-plate chooser appears when the plate layout
    read reliably.
    """
    plate = session.plate_size()
    plate_note = (f"The build plate is {plate[0]:g} by {plate[1]:g} mm; "
                  f"its centre is at X {plate[0] / 2:g}, Y {plate[1] / 2:g}."
                  if plate else
                  "Plate size unknown for this printer profile.")
    plates = session.plates()
    multi = len(plates) > 1
    grid_ok = session.plate_grid()["reliable"]
    plate_of = {oid: p["id"] for p in plates for oid in p["object_ids"]}
    origins = {p["id"]: session.plate_origin(p["id"]) for p in plates}

    def object_fieldset(o):
        x, y = placement_anchor(session, o)
        # Show positions in the object's own plate's coordinates.
        origin = origins.get(plate_of.get(o["id"])) or (0.0, 0.0)
        # ...and as the model's real centre, not the item's anchor
        # point (they differ for a model whose own origin is a corner).
        (fw, fd), (cx_off, cy_off), readable = session.object_footprint(
            o["id"])
        x, y = x - origin[0] + cx_off, y - origin[1] + cy_off
        where = _describe_position(x, y, plate,
                                   (fw, fd) if readable else None)
        facts = session.object_transform_facts(o["id"])
        transform_html = ""
        if facts:
            # Staged rotations and scalings must be VISIBLE before the
            # save, like every other staged change - showing only the
            # saved state read as "typing 45 did nothing" (Edis,
            # 2026-08-27).
            staged_rot = next(
                (c for c in session.pending if c["kind"] == "rotate"
                 and c["objectid"] == o["id"]), None)
            staged_scale = next(
                (c for c in session.pending if c["kind"] == "scale"
                 and c["objectid"] == o["id"]), None)
            if facts["z_rotation_degrees"] is not None:
                base_deg = facts["z_rotation_degrees"]
                rot_now = (f"Currently rotated {base_deg:.1f} degrees "
                           "around the vertical axis.")
                if staged_rot:
                    after = (base_deg + staged_rot["degrees"]) % 360
                    rot_now += (f" A turn by {staged_rot['degrees']:g} "
                                "degrees is staged, not saved - saving "
                                f"makes it {after:.1f} degrees.")
            else:
                rot_now = ("This object carries a 3D rotation (from the "
                           "slicer, a tilt or auto-orient); the rotate "
                           "field below still turns it further around "
                           "the vertical axis.")
                if staged_rot:
                    rot_now += (f" A turn by {staged_rot['degrees']:g} "
                                "degrees is staged, not saved.")
            for tilt in session.pending:
                if tilt["kind"] == "tilt" and tilt["objectid"] == o["id"]:
                    rot_now += (f" A tilt of {tilt['degrees']:g} degrees "
                                f"around the {tilt['axis'].upper()} axis "
                                "is staged, not saved.")
            if session.orient_is_drop(o["id"]):
                rot_now += (" Setting it down onto the plate is staged, "
                            "not saved.")
            else:
                turn = next((c for c in session.pending
                             if c["kind"] == "orient"
                             and c["objectid"] == o["id"]), None)
                if turn:
                    rot_now += (f" A turn ({turn['new']}) is staged, "
                                "not saved.")
            if staged_scale:
                size_now = str(staged_scale["new"]).rstrip("%")
                rot_now += (f" A size change to {staged_scale['new']} "
                            "is staged, not saved (the saved size is "
                            f"{facts['scale_percent']:.1f}).")
            else:
                size_now = f"{facts['scale_percent']:.1f}"
            if any(c["kind"] == "stretch" and c["objectid"] == o["id"]
                   for c in session.pending):
                rot_now += (" A change of its width, depth or height is "
                            "staged, not saved.")
            oid = esc(o["id"])
            transform_html = f"""
  <p>{esc(rot_now)}</p>
  <div class="setting-row">
    <label for="f-rot__{oid}">Rotate by degrees around the vertical Z
    axis (counterclockwise seen from above; 0 means no change)</label>
    <input type="text" inputmode="decimal" id="f-rot__{oid}"
           name="rot__{oid}" value="0" size="10">
  </div>
  <div class="setting-row">
    <label for="f-rotx__{oid}">Tilt by degrees around the X axis, the
    left to right axis (a positive number tips the top toward the
    front; 0 means no change)</label>
    <input type="text" inputmode="decimal" id="f-rotx__{oid}"
           name="rotx__{oid}" value="0" size="10">
  </div>
  <div class="setting-row">
    <label for="f-roty__{oid}">Tilt by degrees around the Y axis, the
    front to back axis (a positive number tips the top toward the
    right; 0 means no change)</label>
    <input type="text" inputmode="decimal" id="f-roty__{oid}"
           name="roty__{oid}" value="0" size="10">
  </div>
  <p class="hint">A tilt turns the object about its own centre and
  keeps it resting on the plate. Parts that hang over after a tilt
  usually need supports (Support tab).</p>
  <div class="setting-row">
    <label for="f-scale__{oid}">Size in percent of the imported model,
    all directions together (currently {esc(size_now)}; 100 is the
    original size)</label>
    <input type="text" inputmode="decimal" id="f-scale__{oid}"
           name="scale__{oid}" value="{esc(size_now)}" size="10">
    <input type="hidden" name="basescale__{oid}" value="{esc(size_now)}">
  </div>
  {_axis_size_html(session, o)}"""
        replate_html = ""
        current_pid = plate_of.get(o["id"])
        staged_new = next((c for c in session.pending
                           if c["kind"] == "replate_new"
                           and c["objectid"] == o["id"]), None)
        if grid_ok and current_pid is not None:
            options = "".join(
                f'<option value="{esc(p["id"])}"'
                + (" selected" if p["id"] == current_pid
                   and not staged_new else "")
                + f'>Plate {esc(p["id"])}'
                + (f' - {esc(p["name"])}' if p["name"] else "")
                + (" (current)" if p["id"] == current_pid else "")
                + "</option>"
                for p in plates)
            options += ('<option value="new"'
                        + (" selected" if staged_new else "")
                        + ">A new plate (added when you save)</option>")
            replate_html = f"""
  <div class="setting-row">
    <label for="f-replate__{esc(o['id'])}">Move to plate (the object is
    centred on the plate you pick){" - a move to a new plate is staged, not saved" if staged_new else ""}</label>
    <select id="f-replate__{esc(o['id'])}" name="replate__{esc(o['id'])}">
      {options}
    </select>
  </div>"""
        removed = o["id"] in session.removed_ids()
        staged_copies = next((c for c in session.pending
                              if c["kind"] == "copy"
                              and c["objectid"] == o["id"]), None)
        if removed:
            ops_html = (f'<p class="unsaved-note">Removal of {esc(o["name"])} '
                        "is staged, not saved - discard it on Review "
                        "changes to keep the object.</p>")
        else:
            copies_note = (f" {staged_copies['count']} copies are staged, "
                           "not saved." if staged_copies else "")
            ops_html = f"""
  <div class="setting-row">
    <label for="f-copies__{esc(o['id'])}">Make copies of {esc(o['name'])} -
    how many more (they are laid out with the rest of the plate, spilling onto new plates when they do not fit){esc(copies_note)}</label>
    <input type="text" inputmode="numeric" id="f-copies__{esc(o['id'])}"
           name="copies__{esc(o['id'])}" value="1" size="4">
    <button name="copy" value="{esc(o['id'])}">Make the copies of
    {esc(o['name'])}</button>
  </div>
  <button name="remove" value="{esc(o['id'])}">Remove {esc(o['name'])}
  from the project (staged; discard on Review changes to undo)</button>"""
        return f"""
<fieldset data-objectid="{esc(o['id'])}">
  <legend>{esc(o['name'])} (object {esc(o['id'])})</legend>
  <p>{esc(where)}</p>
  <p><button type="button" class="view-select" hidden
     data-objectid="{esc(o['id'])}" aria-pressed="false">Show
     {esc(o['name'])} in the 3D view</button>
     <span class="view-note" data-view-note="{esc(o['id'])}"></span></p>
  <div class="setting-row">
    <label for="f-x__{esc(o['id'])}">Centre X in millimetres</label>
    <input type="text" inputmode="decimal" id="f-x__{esc(o['id'])}"
           name="x__{esc(o['id'])}" value="{x:g}" size="10">
  </div>
  <div class="setting-row">
    <label for="f-y__{esc(o['id'])}">Centre Y in millimetres</label>
    <input type="text" inputmode="decimal" id="f-y__{esc(o['id'])}"
           name="y__{esc(o['id'])}" value="{y:g}" size="10">
  </div>
  {transform_html}
  {replate_html}
  {ops_html}
  {"<button name='centre' value='" + esc(o['id']) + "'>Centre "
   + esc(o['name']) + " on its plate</button>" if plate else ""}
  <button name="orient" value="{esc(o['id'])}">Auto-orient
  {esc(o['name'])} - turn its most printable side onto the plate</button>
  <div class="setting-row">
    <label for="f-lay__{esc(o['id'])}">Or choose yourself which side of
    {esc(o['name'])} faces down</label>
    <select id="f-lay__{esc(o['id'])}" name="lay_side__{esc(o['id'])}">
      {"".join(f'<option value="{esc(k)}">{esc(v)}</option>'
               for k, v in session.LAY_SIDES.items())}
    </select>
    <button name="lay" value="{esc(o['id'])}">Turn {esc(o['name'])} so
    the chosen side faces down</button>
  </div>
  <p><a href="/project/object/{esc(o['id'])}">Settings for
  {esc(o['name'])} only - override project settings for just this
  object{_override_count_note(session, o['id'])}</a></p>
</fieldset>"""

    def auto_buttons(pid):
        spill = f"""
  <button name="arrange_spill" value="{esc(pid)}">Arrange this plate,
  moving what does not fit onto new plates</button>"""
        return f"""
  <button name="arrange" value="{esc(pid)}">Arrange this plate
  automatically - give every object its own spot</button>{spill}
  <button name="orient_plate" value="{esc(pid)}">Auto-orient every
  object on this plate</button>"""

    def add_model_html(pid):
        staged = [c for c in session.pending if c["kind"] == "add_model"]
        note = ("".join(f" {esc(c['label'])} is staged, not saved."
                        for c in staged))
        # A form of its own (below the page's), so that no other button
        # sends the files along.
        form = f"add-model-form-{esc(pid)}"
        where = f"plate {pid}" if multi else "the plate"
        choose = _file_field(
            f"f-addfiles__{pid}", f"Add model files to {where}: choose STL, "
            "STEP or OBJ files on this computer", _MODEL_FILES,
            form=f"add-model-form-{pid}")
        return f"""
  <div class="setting-row">
    {choose}
    <label for="f-addmodel__{esc(pid)}">Or type the full path of a model
    file{" on the server" if server else ""}</label>
    <input type="text" id="f-addmodel__{esc(pid)}" name="addmodel__{esc(pid)}"
           value="" size="60" form="{form}">
    {browse_button(f"f-addmodel__{pid}", "model", "the model file")}
    <p class="hint">New models are laid out with the rest of the plate,
    spilling onto new plates when they do not fit.{note}</p>
    <button name="add_model" value="{esc(pid)}" form="{form}"
    id="btn-addmodel__{esc(pid)}">Add the model files to
    {esc(where)}</button>
  </div>"""

    def add_model_forms(pids):
        return "".join(
            f'<form id="add-model-form-{esc(pid)}" method="post" '
            f'action="/project/placement" {_UPLOAD_FORM}></form>'
            for pid in pids)

    objs = session.objects()
    add_pids = [p["id"] for p in plates]
    if not multi:
        pid = (plates[0]["id"] if plates else "") or "all"
        add_pids = [pid]
        rows = (auto_buttons(pid) + add_model_html(pid)
                + "".join(object_fieldset(o) for o in objs))
    else:
        by_plate = {}
        loose = []
        for o in objs:
            pid = plate_of.get(o["id"])
            (by_plate.setdefault(pid, []) if pid else loose).append(o)
        parts = []
        for p in plates:
            members = by_plate.get(p["id"], [])
            title = f"Plate {esc(p['id'])}"
            if p["name"]:
                title += f" - {esc(p['name'])}"
            body = ("".join(object_fieldset(o) for o in members)
                    or "<p>Nothing on this plate.</p>")
            buttons = ""
            if members:
                # Arranging needs the reliable plate grid; orienting
                # keeps each object's spot, so it works regardless.
                buttons = (auto_buttons(p["id"]) if grid_ok else f"""
  <button name="orient_plate" value="{esc(p['id'])}">Auto-orient every
  object on this plate</button>""")
            parts.append(f"<h3>{title}</h3>{buttons}"
                         f"{add_model_html(p['id'])}{body}")
        if loose:
            parts.append("<h3>Not assigned to a plate</h3>"
                         + "".join(object_fieldset(o) for o in loose))
        rows = "".join(parts)
        coord_note = ("Positions are given per plate: X 0 to "
                      f"{plate[0]:g} and Y 0 to {plate[1]:g} on each "
                      "plate." if plate and grid_ok else "")
        if coord_note:
            plate_note += " " + coord_note

    auto_note = (
        "Two automatic commands are available. Arrange gives every "
        f"object on a plate its own spot with at least "
        f"{geometry.ARRANGE_GAP_MM:g} mm of air in between - the cure "
        "when imported parts sit on top of each other. Auto-orient "
        "turns an object so its most printable side lies flat on the "
        "plate. Both can take a few seconds on detailed models, and "
        "both only stage changes - nothing is written until you save.")
    inner = f"""
<div class="with-view">
<div class="view-fields">
<p>{esc(plate_note)} <a href="#view-panel">Jump to the 3D view.</a></p>
{_empty_plates_html(session, "/project/placement")}
<p>{esc(auto_note)}</p>
<form method="post" action="/project/placement">
  {rows}
  <button class="primary" id="btn-apply-placement">Apply changes on this
  tab</button>
</form>
{add_model_forms(add_pids)}
</div>
{_view_panel(session)}
</div>"""
    return _editor_page(session, "placement", inner, msg=msg, wide=True,
                        scripts=("three.min.js", "viewport.js"))


def _view_panel(session):
    """The 3D view of the plate, beside the Placement fields.

    A mirror, never the master: everything drawn here exists as a
    real control on the tab. The stage (the canvas) is hidden from
    screen readers; what they meet is this heading, the summary
    sentence, the plate chooser, the view buttons and the status
    line - all real HTML. The summary is rendered without reading
    any mesh (cheap on a 36-plate project); the script adds the
    edge-overhang facts once the shapes are loaded.
    """
    choices = viewport.plate_choices(session)
    chooser = ""
    if choices:
        options = "".join(
            f'<option value="{esc(pid)}"'
            + (" selected" if pid == viewport.default_plate(session) else "")
            + f">{esc(label)}</option>" for pid, label in choices)
        chooser = f"""
    <label for="view-plate">Plate shown</label>
    <select id="view-plate">{options}
      <option value="all">All plates (slower on big projects)</option>
    </select>"""
    summary = viewport.describe(_cheap_scene(session))
    return f"""
<section class="view-panel" id="view-panel" aria-labelledby="view-heading"
         data-scene-url="/api/scene" data-project="{esc(session.path.name)}">
  <h2 id="view-heading">3D view</h2>
  <p class="view-note" id="view-summary">{esc(summary)}</p>
  <div class="view-toolbar">{chooser}
    <button type="button" id="view-fit">Fit to plate</button>
    <button type="button" id="view-top">From above</button>
    <button type="button" id="view-front">From the front</button>
    <button type="button" id="view-angle">From the front left</button>
    <button type="button" id="view-zoom-in">Zoom in</button>
    <button type="button" id="view-zoom-out">Zoom out</button>
  </div>
  <div class="view-stage" id="view-stage" aria-hidden="true"></div>
  <p class="view-status" id="view-status" role="status"></p>
  <ul class="legend-list" id="view-legend" aria-label="Colours in the 3D view"></ul>
  <p class="view-note">With a mouse: drag on empty space to turn the
  view, use the wheel to zoom, right-drag to slide, click an object to
  select it, and drag an object to move it - that stages the same move
  the X and Y fields do, for review and saving like any other change.
  The buttons above and the fields beside the view do everything the
  mouse does, so nothing here needs the picture.</p>
</section>"""


def _cheap_scene(session):
    """The scene facts that cost no mesh reading, for the summary
    sentence at page-render time."""
    plates = session.plates()
    pid = viewport.default_plate(session)
    members = set()
    for p in plates:
        if p["id"] == pid:
            members = set(p["object_ids"])
    for c in session.pending:
        if c.get("kind") == "replate":
            if c["target"] == pid:
                members.add(c["objectid"])
            else:
                members.discard(c["objectid"])
    objs = [{"name": o["name"], "off_plate": False}
            for o in session.objects()
            if o["id"] in members or not plates]
    return {"objects": objs, "all_plates": False, "shown_plate": pid}


def _override_count_note(session, objectid):
    n = len(session.effective_object_overrides(objectid))
    if not n:
        return ""
    return f" ({n} override{'s' if n != 1 else ''} set)"


def render_object_page(session, objectid, q="", msg=None):
    """Per-object settings: the accessible version of Studio's object
    panel (which is mouse-only - the reason this page exists).

    An override applies to this one object; everything else keeps the
    project-wide value. Existing overrides are editable and removable;
    a curated shortlist plus a search over everything OrcaSlicer reads
    from an object lets new overrides be added. All staged and saved like any other change.
    """
    objs = {o["id"]: o for o in session.objects()}
    o = objs[objectid]
    overrides = session.effective_object_overrides(objectid)

    def row(key, value, note=""):
        control, options = session.catalog.control_for(key, value)
        help_text = session.catalog.help_for(key)
        unit = session.catalog.unit_for(key)
        shown_help = _first_sentences(help_text)
        bits = [shown_help, f"Unit: {unit}." if unit else "", note]
        hint = " ".join(b for b in bits if b)
        # The rest of a long explanation is on the setting's own page.
        more = ("" if shown_help == " ".join(help_text.split()) else
                f'<p class="hint"><a href="/project/setting/{esc(key)}">All '
                f"about {esc(session.catalog.label_for(key))}</a></p>")
        hint_id = f"h-obj-{key}"
        hint_html = (f'<p class="hint" id="{hint_id}">{esc(hint)}</p>'
                     if hint else "")
        input_html = _control_html(key, value, control, options,
                                   field_name=f"obj__{key}",
                                   described_by=hint_id if hint else None)
        return f"""
<div class="setting-row">
  <label for="f-obj__{esc(key)}">{esc(session.catalog.label_for(key))}
    <span class="raw-key">({esc(key)})</span></label>
  {input_html}
  <input type="hidden" name="base__obj__{esc(key)}"
         value="{esc(str(value))}">
  {hint_html}{more}
</div>"""

    def companion_note(key):
        comps = [c for c in session.catalog.OBJECT_COMPANION_KEYS.get(key, ())
                 if c in session.settings]
        if not comps:
            return ""
        return ("Changing this also sets " + " and ".join(comps)
                + " for this object, exactly as the slicer does.")

    def nozzles_note(key, value):
        if isinstance(session.settings.get(key), list) and "," in value:
            return ("One value for each kind of nozzle. One value alone "
                    "counts for all of them.")
        return ""

    # Section 1: overrides already on this object.
    if overrides:
        current_rows = "".join(
            row(k, v, note=companion_note(k) or nozzles_note(k, v))
            for k, v in sorted(overrides.items()))
        current_html = f"""
<h3>Overrides now on this object</h3>
<p>These settings differ from the project settings for
{esc(o['name'])} alone.</p>
{current_rows}"""
        remove_rows = "".join(
            "<li>" + _button_form(
                f"/project/object/{esc(objectid)}",
                f"Remove the {session.catalog.label_for(k)} override - back to the "
                f"project value {session.object_base_value(k)}",
                hidden={"remove": k}) + "</li>"
            for k in sorted(overrides))
        remove_html = f"""
<h3>Remove an override</h3>
<ul class="plain-list">{remove_rows}</ul>"""
    else:
        current_html = ("<p>No overrides yet - this object uses the "
                        "project settings for everything.</p>")
        remove_html = ""

    # Section 2: the curated shortlist, prefilled with project values.
    speeds = session.catalog.OBJECT_SPEED_KEYS
    offered = [key for key in session.catalog.OBJECT_CURATED_KEYS
               if key not in overrides and session.can_be_own(key)]
    shortlist = "".join(
        row(key, session.object_base_value(key), note=companion_note(key))
        for key in offered if key not in speeds)

    def plain_row(key):
        value = session.object_base_value(key)
        return row(key, value, note=nozzles_note(key, value))

    speed_rows = "".join(plain_row(key) for key in offered if key in speeds)
    if speed_rows:
        speed_rows = f"""
<h3>Speeds for this object only</h3>
<p>These do not change the first layer. It has its own speeds, which
are the same for all objects and are on the Speed tab.</p>
{speed_rows}"""

    # Section 3: search results over everything an object can have.
    results_html = ""
    if q:
        terms = q.lower().split()
        matches = []
        shown = set(overrides) | set(session.catalog.OBJECT_CURATED_KEYS)
        for key in sorted(session.settings):
            if key in shown or not session.can_be_own(key):
                continue
            text = (key + " " + session.catalog.label_for(key)).lower()
            if all(t in text for t in terms):
                matches.append(key)
        rows_html = "".join(plain_row(key) for key in matches[:20])
        more = (f"<p>Only the first 20 of {len(matches)} matches are "
                "shown - refine the search.</p>"
                if len(matches) > 20 else "")
        results_html = f"""
<h3>Search results for {esc(q)}</h3>
{rows_html or "<p>No setting of an object matches that search.</p>"}
{more}"""

    body = f"""
<h1>Object settings - {esc(o['name'])}</h1>
<p>Overrides set here apply to {esc(o['name'])} ONLY; every other
object keeps the project settings. This is Orca-Accessible-Wrapper's accessible
version of the slicer's per-object settings panel. Changes stage like
everything else - review and save when ready.</p>
<h2 id="tab-heading" tabindex="-1">Overrides</h2>
<form method="post" action="/project/object/{esc(objectid)}">
{current_html}
<h3>Set a setting for this object only</h3>
<p>Fields below show the project value; change one to give
{esc(o['name'])} its own value instead.</p>
{shortlist}
{speed_rows}
{results_html}
<button class="primary" id="btn-apply-object">Apply object
settings</button>
</form>
{remove_html}
<h3>Find any other setting to override</h3>
<form method="get" action="/project/object/{esc(objectid)}"
      class="inline-form">
  <label for="f-obj-search">Search the settings an object can have of
  its own</label>
  <input type="text" id="f-obj-search" name="q" value="{esc(q)}">
  <button>Search</button>
</form>
<p><a href="/project/placement">Back to Placement</a></p>
{_bottom_bar(session, return_to=f"/project/object/{objectid}")}
"""
    return page(f"Object settings - {o['name']}", body, msg=msg,
                project=session.path.name)


def _off_plate_warning(x, y, plate, footprint):
    """' WARNING: ...' when the footprint centred at (x, y) - or the
    centre point itself, without a readable footprint - leaves the
    plate; '' otherwise."""
    w, d = footprint or (0.0, 0.0)
    if (x - w / 2 < -0.01 or y - d / 2 < -0.01
            or x + w / 2 > plate[0] + 0.01 or y + d / 2 > plate[1] + 0.01):
        if footprint and 0 <= x <= plate[0] and 0 <= y <= plate[1]:
            return (" WARNING: part of it is outside the build plate "
                    f"(it is {w:g} by {d:g} mm).")
        return " WARNING: this is outside the build plate."
    return ""


def _describe_position(x, y, plate, footprint=None):
    """A position in words: 'centre of the plate' or offsets from
    centre. x, y is the model's real centre; footprint its (width,
    depth), so a model whose centre is on the plate but whose edge
    is not still gets the warning."""
    if not plate:
        return f"Position: X {x:g} mm, Y {y:g} mm."
    cx, cy = plate[0] / 2, plate[1] / 2
    dx, dy = x - cx, y - cy
    outside = _off_plate_warning(x, y, plate, footprint)
    if abs(dx) < 0.5 and abs(dy) < 0.5:
        return "Currently at the centre of the plate." + outside
    parts = []
    if abs(dx) >= 0.5:
        parts.append(f"{abs(dx):g} mm {'right' if dx > 0 else 'left'} of centre")
    if abs(dy) >= 0.5:
        parts.append(f"{abs(dy):g} mm toward the "
                     f"{'back' if dy > 0 else 'front'}")
    return "Currently " + " and ".join(parts) + "." + outside


def _setting_link(session, key):
    """One 'key - current value' line linking to the setting's editor."""
    value = session.effective_setting(key)
    if isinstance(value, list):
        preview = ", ".join(str(v) for v in value[:3])
        if len(value) > 3:
            preview += f", and {len(value) - 3} more"
        preview += " (list)"
    else:
        preview = str(value)
    if len(preview) > 70:
        preview = preview[:67] + "..."
    label = session.catalog.label_for(key)
    shown_label = (f"{label} ({key})" if label != key else key)
    staged = any(c["kind"] == "setting" and c["key"] == key
                 for c in session.pending)
    staged_note = " - changed, not saved yet" if staged else ""
    return (f'<li><a href="/project/setting/{esc(key)}">{esc(shown_label)}'
            f"</a> - current value: {esc(preview)}{esc(staged_note)}</li>")


# The overview's groups, in reading order, with plain descriptions.
_SCOPE_GROUPS = [
    ("process", "Print process settings",
     "How the model is sliced and printed: layers, walls, infill, "
     "supports, speeds, adhesion."),
    ("filament", "Filament settings",
     "Material behaviour: temperatures, cooling, flow. Most are lists "
     "with values per filament."),
    ("machine", "Printer settings",
     "The machine itself: size, nozzles, extruders, machine G-code. "
     "Rarely needs changing by hand."),
]


def _layer_event_form(session, pid, multi, check):
    """The add form of one plate: what, after which height, to which
    filament - with a Check button that only describes the height."""
    p = pid
    sfx = f"-{pid}"
    n = session.filament_count()
    what = (check or {}).get("what", "pause")
    height = (check or {}).get("height", "")
    chosen = str((check or {}).get("filament", ""))
    can_change = n > 1 and len(session.plate_filaments(pid)) <= 1
    names = session.filament_names()
    opts = "".join(
        f'<option value="{i + 1}"'
        + (" selected" if chosen == str(i + 1) else "")
        + f">Filament {i + 1}"
        + (f" - {esc(names[i])}" if i < len(names) else "")
        + "</option>" for i in range(n))
    change_rows = ""
    if can_change:
        change_rows = f"""
  <label class="radio-row"><input type="radio" name="what" value="change"
    {"checked" if what == "change" else ""}> Change filament (the
    AMS changes it by itself)</label>
  <div class="setting-row">
    <label for="f-filament{sfx}">To filament (for a filament change)</label>
    <select id="f-filament{sfx}" name="filament">{opts}</select>
  </div>"""
    elif n > 1:
        change_rows = ("<p class='hint'>A filament change is not offered "
                       "here: the objects on this plate already print "
                       "with more than one filament, and the slicer "
                       "drops a change at a height on such a plate. A "
                       "pause works.</p>")
    return f"""
<form method="post" action="/project/layers">
  <input type="hidden" name="plate" value="{esc(p)}">
  <fieldset>
  <legend>Add a pause or a filament change on plate {esc(p)}</legend>
  <label class="radio-row"><input type="radio" name="what" value="pause"
    {"checked" if what != "change" else ""}> Pause (to put in a
    magnet, a nut, a coin or a tag)</label>
  {change_rows}
  <div class="setting-row">
    <label for="f-height{sfx}">After this height (mm)</label>
    <p class="hint" id="h-height{sfx}">Everything up to this height is
       printed first. It is rounded to the nearest layer; Check this
       height tells you which layer that is and what is printed just
       before and after.</p>
    <input type="text" id="f-height{sfx}" name="height" inputmode="decimal"
      size="8" autocomplete="off" value="{esc(str(height))}"
      aria-describedby="h-height{sfx}">
  </div>
  </fieldset>
  <button name="check" value="1" id="btn-check{sfx}">Check this
  height</button>
  <button class="primary" name="add" value="1" id="btn-add{sfx}">Add
  it</button>
</form>"""


def render_layers_tab(session, check=None, openings=None, msg=None):
    """Pauses and filament changes at a height, per plate.

    check: {"plate", "what", "height", "filament", "lines"} - the
    description of a height the user asked about (nothing staged).
    openings: {"plate", "found"} - the heights where an opening gets
    covered, when the user asked for them (a few seconds of work)."""
    plates = session.plates() or [{"id": "1", "name": ""}]
    multi = len(plates) > 1
    sections = []
    for plate in plates:
        pid = plate["id"]
        layers = session.plate_layers(pid)
        tops = layers["tops"]
        head = (f"<h3>Plate {esc(pid)}"
                + (f" ({esc(plate['name'])})" if plate.get("name") else "")
                + "</h3>")
        if not tops:
            sections.append(head + "<p>Nothing to print on this plate, "
                            "so there are no layers.</p>")
            continue
        steps = sorted({o["layer_height"] for o in layers["objects"]})
        used = sorted(f for f in session.plate_filaments(pid) if f)
        facts = (f"About {len(tops)} layers, up to {tops[-1]:.2f} mm: "
                 f"the first layer {tops[0]:.2f} mm, then "
                 + " or ".join(f"{s:.2f}" for s in steps)
                 + " mm per layer. ")
        if used:
            facts += ("It prints with "
                      + " and ".join(session._filament_words(f)
                                     for f in used) + ".")
        parts = [head, f"<p>{esc(facts)}</p>"]
        parts.extend(f'<p class="unsaved-note">{esc(n)}</p>'
                     for n in layers["notes"])
        events = session.layer_events(pid)
        if events:
            items = []
            for e in events:
                title = session._event_title(e, tops)
                staged = (' <span class="staged">not saved yet</span>'
                          if e["staged"] else "")
                about = " ".join(session.describe_layer_event(pid, e))
                items.append(
                    f"<li><strong>{esc(title[0].upper() + title[1:])}"
                    f"</strong>{staged}. {esc(about)} "
                    + _button_form("/project/layers",
                                   "Remove this " + (
                                       "pause" if e["type"] == 1
                                       else "change"),
                                   hidden={"plate": pid,
                                           "remove": f"{e['top_z']:g}"})
                    + "</li>")
            parts.append("<p>On this plate:</p><ol>" + "".join(items)
                         + "</ol>")
        else:
            parts.append("<p>No pause or filament change on this plate "
                         "yet.</p>")
        mine = check if check and check.get("plate") == pid else None
        if mine and mine.get("lines"):
            parts.append(
                f'<div class="check-result" role="region" '
                f'aria-label="What happens after {esc(mine["height"])} mm">'
                f'<h4 id="check-{esc(pid)}" tabindex="-1">What happens after '
                f'{esc(mine["height"])} mm</h4>'
                + "".join(f"<p>{esc(line)}</p>" for line in mine["lines"])
                + "<p>Nothing is staged yet: press Add it to add this."
                "</p></div>")
        parts.append(_layer_event_form(session, pid, multi, mine))
        found = (openings["found"] if openings
                 and openings.get("plate") == pid else None)
        if found is None:
            parts.append(
                f'<form method="get" action="/project/layers#openings-{esc(pid)}">'
                f'<input type="hidden" name="openings" value="{esc(pid)}">'
                f'<button id="btn-openings-{esc(pid)}">Find the heights '
                "where an opening gets covered</button>"
                '<p class="hint">Cuts every layer of every object and '
                "lists where a pocket or hole gets its roof: the heights "
                "to pause after when something should be sealed inside. "
                "Takes a few seconds on big models.</p></form>")
        else:
            parts.append(_openings_html(pid, found))
        sections.append("".join(parts))
    inner = f"""
<p>A pause stops the printer after a layer, so you can put something
into the print: a magnet, a nut, a coin or an NFC tag. It waits until
you resume it on the printer or in its app. A filament change switches
to another filament of the project from a height on; with an AMS it
happens by itself.</p>
<p class="hint">The slicer stores these in the project, as its layer
slider does. Its slider shows each one on the first layer printed
after it, so a pause after 10.00 mm shows there as 10.20 mm with 0.2
mm layers. Slice again after a change: the pause is in the G-code
only from the next slice on.</p>
{"".join(sections)}"""
    return _editor_page(session, "layers", inner, msg=msg)


def _openings_html(pid, found):
    """The list of heights where an opening gets covered, each with a
    one-press pause after it."""
    head = (f'<h4 id="openings-{esc(pid)}" tabindex="-1">Where an opening '
            "gets covered</h4>")
    if not found:
        return head + ("<p>No opening gets covered anywhere on this "
                       "plate: there is no closed pocket or hole with a "
                       "roof in these models.</p>")
    shown = sorted(sorted(found, key=lambda f: -f[2])[:15])
    more = len(found) - len(shown)
    items = []
    for z, name, area in shown:
        items.append(
            f"<li>After {z:.2f} mm in {esc(name)}: about "
            f"{esc(layer_events.area_words(area))} gets covered by the next "
            "layer. "
            + _button_form("/project/layers", f"Pause after {z:.2f} mm",
                           hidden={"plate": pid, "what": "pause",
                                   "height": f"{z:g}", "add": "1"})
            + "</li>")
    note = (f"<p>{more} smaller ones are not listed.</p>" if more > 0
            else "")
    return (head + f"<p>{len(found)} found, listed from the bottom up. "
            "A model with a hollow inside (a boat's cabin, a box with a "
            "lid) lists its roofs too; a hidden pocket for a magnet "
            "shows as one clear line.</p><ul>" + "".join(items) + "</ul>"
            + note)


def render_all_tab(session, query, msg=None):
    """All settings - the completeness guarantee.

    Without a search: EVERY key in the project, grouped by scope
    (process / filament / printer) under navigable headings.
    With a search: a flat result list; every word must match somewhere
    in the key or its friendly label, so "tree branch" finds
    tree_support_branch_diameter.
    """
    words = (query or "").strip().lower().split()
    search_form = f"""
<form method="get" action="/project/all" role="search">
  <label for="q">Search all {len(session.settings)} settings by name</label>
  <input type="search" id="q" name="q" value="{esc(query or '')}" size="30">
  <button>Search</button>
</form>"""

    if words:
        hits = []
        for key in sorted(session.settings):
            haystack = key.lower() + " " + session.catalog.label_for(key).lower()
            if all(w in haystack for w in words):
                hits.append(key)
        total = len(hits)
        rows = [_setting_link(session, key) for key in hits[:150]]
        count_line = (f"{total} settings match '{query}'."
                      + ("" if total <= 150 else " Showing the first 150 - "
                         "narrow the search to see the rest."))
        inner = (search_form + f"<p>{esc(count_line)}</p>"
                 + f'<ul class="plain-list">{"".join(rows)}</ul>')
        return _editor_page(session, "all", inner, msg=msg)

    # No search: the complete grouped overview.
    by_scope = {"process": [], "filament": [], "machine": []}
    for key in sorted(session.settings):
        scope = session.scope_of(key)
        by_scope.setdefault(scope, []).append(key)

    sections = []
    for scope, heading, description in _SCOPE_GROUPS:
        keys = by_scope.get(scope, [])
        if not keys:
            continue
        rows = "".join(_setting_link(session, key) for key in keys)
        sections.append(
            f"<h3>{esc(heading)} ({len(keys)})</h3>"
            f'<p class="hint">{esc(description)}</p>'
            f'<ul class="plain-list">{rows}</ul>'
        )
    inner = (search_form
             + f"<p>Every setting in this project - all "
               f"{len(session.settings)} of them - grouped below. "
               "Each one opens its own edit page.</p>"
             + "".join(sections))
    return _editor_page(session, "all", inner, msg=msg)


def render_setting_page(session, key, msg=None):
    """One setting's own edit page - covers every key in the file."""
    value = session.effective_setting(key)
    control, options = session.catalog.control_for(key, value)
    label = session.catalog.label_for(key)
    title = f"{label} ({key})" if label != key else key
    help_text = session.catalog.help_for(key)
    unit = session.catalog.unit_for(key)
    about = _paragraphs(help_text) + (f"<p>Unit: {esc(unit)}.</p>"
                                      if unit else "")
    if about:
        about = f'<div id="about">{about}</div>'
    described_by = ("about" if about and len(help_text) <= SHORT_HELP
                    else None)

    if isinstance(value, list):
        # Give each slot the most meaningful name we can: per-filament
        # lists name the filament; filament blocks name filament and
        # nozzle variant; anything else is numbered plainly.
        n = session.filament_count()
        scope = session.scope_of(key)
        length = len(value)

        def slot_label(i):
            if scope == "filament" and n and length == n:
                return f"Filament {i + 1} of {n}"
            if scope == "filament" and n and length % n == 0:
                k = length // n
                return (f"Filament {i // k + 1} of {n}, "
                        f"nozzle variant {i % k + 1} of {k}")
            if length == 2 and scope == "machine":
                return ("Left nozzle" if i == 0 else "Right nozzle")
            return f"Value {i + 1} of {length}"

        fields = "".join(f"""
<div class="setting-row">
  <label for="f-{esc(key)}__{i}">{esc(slot_label(i))}</label>
  {_control_html(key, v, control, options, field_name=f"{key}__{i}")}
</div>""" for i, v in enumerate(value))
        list_note = ("<p class='hint'>This is a list setting - every slot "
                     "is shown and edited here; the list's length is kept "
                     "in step automatically.</p>")
    else:
        fields = f"""
<div class="setting-row">
  <label for="f-{esc(key)}">{
      esc(label) if control == "checkbox" else "New value"}</label>
  {_control_html(key, value, control, options, described_by=described_by)}
</div>"""
        list_note = ""

    body = f"""
<h1>Setting: {esc(title)}</h1>
{about}
{list_note}
<form method="post" action="/project/setting/{esc(key)}">
  {fields}
  <button class="primary" id="btn-apply-setting">Apply this change</button>
</form>
<p><a href="/project/all">Back to All settings</a></p>
{_bottom_bar(session, return_to=f"/project/setting/{key}")}
"""
    return page(title, body, msg=msg, project=session.path.name)


def render_review(session, msg=None):
    """The pending-changes list: old value, new value, discard controls.

    One change discards with its own button (landing back on the page
    it was staged from). With several waiting there are also per-change
    tick boxes plus "Discard the ticked changes" and "Discard all" -
    both asked for by Edis on 2026-08-31, after one-at-a-time discarding
    proved slow in real use.
    """
    if not session.pending:
        inner = "<p>No staged changes. Everything shown is saved.</p>"
    else:
        n = len(session.pending)
        multi = n > 1
        rows = []
        for i, c in enumerate(session.pending):
            old = _shown_value(c["old"])
            new = _shown_value(c["new"])
            what = f"from {esc(old)} to {esc(new)}"
            if c["old"] == c["new"] and "instead" in c:
                # A preset staged with it would change the value.
                what = (f"stays {esc(new)}; the new preset alone would make "
                        f"it {esc(_shown_value(c['instead']))}")
            tick = ""
            if multi:
                tick = f"""
  <label class="radio-row"><input type="checkbox" name="drop"
    value="{i}"> Tick to discard: {esc(c['label'])}</label>"""
            rows.append(f"""
<li>
  <strong>{esc(c['label'])}</strong>: {what}
  <button name="index" value="{i}">Discard this change</button>{tick}
</li>""")
        multi_note = ""
        multi_buttons = ""
        if multi:
            multi_note = ("""
<p class="hint">Discard this change drops one change and returns you
to the page it was staged from. To drop several at once, tick them and
press Discard the ticked changes - or press Discard all.</p>""")
            multi_buttons = f"""
<p>
  <button name="selected" value="1">Discard the ticked changes</button>
  <button name="all" value="1">Discard all {n} staged changes</button>
</p>"""
        own = ""
        if any(c.get("saved_settings") for c in session.pending):
            own = _own_settings_html(session)
        if own:
            own = f"""
<h3>Objects that keep their own settings</h3>
<p>Your saved settings do not change these:</p>
{own}"""
        inner = f"""
<p>These changes are staged and will be written when you press
Save all changes:</p>{multi_note}
<form method="post" action="/project/discard">
<ol class="review-list">{''.join(rows)}</ol>
{multi_buttons}
</form>{own}"""
    return _editor_page(session, "review", inner, msg=msg)


def render_backups_tab(session, msg=None):
    """The restore-a-previous-version page.

    Every save first copies the outgoing version into the project's
    backups folder; this page lists those copies newest first, each
    with its own restore button. A restore backs up the current
    version too, so it can itself be undone - stated right here so the
    button is never a leap of faith.
    """
    backups = session.list_backups()
    if not backups:
        inner = ("<p>No backups yet. The first time you save a change, "
                 "the version being replaced is stored here "
                 "automatically.</p>")
    else:
        pending_note = ""
        if session.pending:
            n = len(session.pending)
            pending_note = (
                f'<p class="unsaved-note">You have {n} staged '
                f'change{"s" if n != 1 else ""} not saved yet. '
                "Restoring a backup discards them - they describe "
                "edits to the version being replaced.</p>")
        rows = []
        for b in backups:
            rows.append(f"""
<li>
  <strong>{esc(b['name'])}</strong> - holds the version last saved
  {esc(b['version_saved'])}.
  {_button_form('/project/backups', 'Restore this version',
                hidden={'backup': b['name']})}
</li>""")
        inner = f"""
<p>Every save stores the version being replaced here, newest first
(the last {session.BACKUP_KEEP} are kept). Restoring swaps the project
file back to that version - and the version you have now is backed up
first, so a restore can itself be undone from this same page.</p>
{pending_note}
<ol class="review-list">{''.join(rows)}</ol>
<p>The backups live in the backups folder next to your project
file.</p>"""
    return _editor_page(session, "backups", inner, msg=msg)


def _shown_value(v):
    if isinstance(v, (list, tuple)):
        return ", ".join(f"{x:g}" if isinstance(x, float) else str(x)
                         for x in v)
    if v is None:
        return "(not set)"
    return str(v)


def render_slice(session, blocked_by_pending, msg=None,
                 warnings=None):
    """Screen 5 - slice (or refuse politely with unsaved changes).

    Orca-Accessible-Wrapper runs the slicer's engine invisibly and reads the
    result back in words.

    warnings: the pre-flight list (preflight.warnings), spoken ABOVE
    the Slice now button so a doomed job is heard about before the
    engine spends minutes on it. None means they were not run; an empty list says so in words - silence would
    leave a screen-reader user wondering whether the check ran.
    """
    if blocked_by_pending:
        n = len(session.pending)
        body = f"""
<h1>Save before slicing</h1>
<p>You have {n} staged change{'s' if n != 1 else ''} that are not in the
file yet. Save them first, then slice.</p>
<p><a class="button primary" href="/project/review">Review changes</a></p>
<p><a class="button" href="/project/quality">Back to editing</a></p>
"""
        return page("Save before slicing", body, msg=msg,
                    project=session.path.name)
    plates = session.plates()
    plate_field = ""
    if len(plates) > 1:
        rows = ['<label class="radio-row"><input type="radio" '
                'name="plate" value="0" checked> All plates</label>']
        for p in plates:
            n = len(p["object_ids"])
            if not n:
                rows.append(f'<p>Plate {esc(str(p["id"]))} is empty - '
                            "nothing to slice there.</p>")
                continue
            rows.append(
                f'<label class="radio-row"><input type="radio" '
                f'name="plate" value="{esc(str(p["id"]))}"> Plate '
                f'{esc(str(p["id"]))} ({n} object'
                f'{"s" if n != 1 else ""})</label>')
        plate_field = ("<fieldset><legend>Which plate to slice"
                       "</legend>" + "".join(rows)
                       + "<p>One plate on its own gives a printable "
                       "file holding only that plate.</p></fieldset>")
    body = f"""
<h1>Slice</h1>
<p>Your project is saved and verified, with your settings inside the
file.</p>
{_preflight_html(warnings)}
{_empty_plates_html(session, "/project/slice")}
<h2>Slice this project</h2>
<p>Orca-Accessible-Wrapper runs OrcaSlicer's slicing engine invisibly and
reads the result back to you in words: print time, filament use,
warnings - plus the G-code file to print.</p>
<form method="post" action="/project/slice">
  {plate_field}
  <button class="primary" id="btn-slice-now">Slice now</button>
</form>
<p><a class="button" href="/project/quality">Back to editing</a></p>
"""
    return page("Slice", body, msg=msg, project=session.path.name)


def _preflight_html(warnings):
    """The 'Warnings before slicing' section of the Slice page."""
    if warnings is None:
        return ""
    if not warnings:
        found = ("<p>Nothing to warn about: supports match the "
                 "overhangs, nothing would be hit when printing one "
                 "object at a time, and every object stands firmly "
                 "on the plate within the printer's height.</p>")
    else:
        items = "".join(f"<li>{esc(w['text'])}</li>" for w in warnings)
        found = f'<ul class="warnings">{items}</ul>'
    return f"""<h2>Warnings before slicing</h2>
<p>Checked by Orca-Accessible-Wrapper from your settings and the objects' real
shapes, before any slicing time is spent. A warning never stops you -
you decide.</p>
{found}"""


def render_slicing(session, job):
    """The in-app slicing progress page.

    app.js polls /api/slice and updates the live region with a
    heartbeat ("Slicing... 40 seconds elapsed."), then moves to the
    report when the engine ends. Without JavaScript the "Check
    progress" link does the same by reloading - the server redirects
    to the report once the job is over.
    """
    what = ("all plates" if job.plate == 0
            else f"plate {job.plate}")
    body = f"""
<h1>Slicing</h1>
<p>{esc(session.path.name)} ({esc(what)}) is being sliced by the
slicer's own engine, invisibly. A single small model takes under a
minute; a full plate can take several. This page announces progress by
itself and moves to the report when the slice ends.</p>
<p id="slice-line" aria-live="polite">{esc(job.describe())}</p>
<form method="post" action="/project/slice-cancel">
  <button id="btn-slice-cancel">Cancel slicing</button>
</form>
<p><a class="button" href="/project/slicing">Check progress now</a></p>
"""
    return page("Slicing", body, project=session.path.name)


def render_building(job, msg=None):
    """The new-job build's progress page (built 2026-09-26).

    A detailed model keeps the engine busy for minutes - the Skyward
    Dragon, 23 million triangles, took eight - so the build runs in
    the background and this page speaks where it is. app.js polls
    /api/build, speaks the stage and time every 15 seconds and moves
    on when the build ends; without JavaScript, "Check progress now"
    reloads and the server moves on.
    """
    body = f"""
<h1>Building the project {esc(job.name)}</h1>
<p>Orca-Accessible-Wrapper is building it from {esc(job.model_name)} with
the slicer's own engine, invisibly. A small model takes seconds; a very
detailed one can take ten minutes or more. This page announces progress
by itself and opens the project when it is built.</p>
<p id="build-line" aria-live="polite">{esc(job.describe())}</p>
<form method="post" action="/building/cancel">
  <button id="btn-build-cancel">Cancel building</button>
</form>
<p><a class="button" href="/building">Check progress now</a></p>
"""
    return page(f"Building the project {job.name}", body, msg=msg)


def _engine_warnings_html(warnings):
    """OrcaSlicer's warnings on the slice report, under their own heading."""
    if not warnings:
        return ""
    items = "".join(f"<li>{esc(w)}</li>" for w in warnings)
    return f"""
<h2 id="warnings">Warnings from OrcaSlicer</h2>
<ul class="warnings">{items}</ul>"""


def render_slice_report(session, job, msg=None, plates=(), can_send=False):
    """The slice report - the headline feature no other slicer has.

    Success: print time, filament use and cost, per-feature breakdown,
    warnings, and the G-code to download - all in words.
    Failure: the engine's own message quoted, and the reassurance that
    the project file is untouched.

    plates: the plate numbers the printable file has G-code for.
    can_send: whether Bambuddy is set up, so that it can be sent there.
    """
    back = """
<p><a class="button" href="/project/slice">Back to the Slice page</a>
<a class="button" href="/project/quality">Back to editing</a></p>"""

    if job.status == "cancelled":
        body = f"""
<h1>Slicing cancelled</h1>
<p>The slice of {esc(session.path.name)} was stopped before it
finished. No printable file was produced, and the project file is
untouched.</p>
{back}"""
        return page("Slicing cancelled", body, msg=msg,
                    project=session.path.name)

    if job.status != "done":
        r = job.report or {}
        problem = r.get("error_string") or r.get("problem") \
            or "The slicer engine gave no reason."
        code = r.get("return_code")
        code_line = (f"<p>The engine's return code was {code}.</p>"
                     if code not in (None, 0) else "")
        where = r.get("out_dir") or str(job.out_dir)
        body = f"""
<h1>Slicing failed</h1>
<p>The slicer engine could not slice {esc(session.path.name)}. Its own
message: <strong>{esc(str(problem))}</strong></p>
{code_line}
<p>The project file is untouched - nothing was changed by trying.
Fix what the message points at (the Placement tab for off-plate
objects, the Filaments tab for filament problems) and slice again.</p>
{_engine_warnings_html(r.get("warnings"))}
<p>The engine's captured output is kept in {esc(str(where))} and the
attempt is recorded on the <a href="/diagnostics">Diagnostics
page</a>.</p>
{back}"""
        return page("Slicing failed", body, msg=msg,
                    project=session.path.name)

    r = job.report
    fil_names = session.settings.get("filament_settings_id") or []
    fil_costs = session.settings.get("filament_cost") or []

    # Filament lines: grams per slot, named, with cost when the preset
    # carries a price per kg.
    by_slot = {}
    for plate in r["plates"]:
        for f in plate["filaments"]:
            by_slot[f["slot"]] = by_slot.get(f["slot"], 0.0) + f["grams"]
    fil_lines, total_cost, cost_known = [], 0.0, True
    for slot in sorted(by_slot):
        grams = by_slot[slot]
        name = (fil_names[slot - 1]
                if isinstance(slot, int) and 1 <= slot <= len(fil_names)
                else "")
        line = (f"Filament {slot}"
                + (f" ({esc(name)})" if name else "")
                + f": {grams:.1f} g")
        cost = 0.0
        try:
            cost = grams / 1000.0 * float(fil_costs[slot - 1])
        except (TypeError, ValueError, IndexError):
            cost_known = False
        if cost > 0:
            line += f", costing about {cost:.2f}"
            total_cost += cost
        fil_lines.append(f"<li>{line}</li>")
    cost_note = ("<li>Total filament cost: about "
                 f"{total_cost:.2f} (from the filament presets' price "
                 "per kilogram)</li>"
                 if cost_known and total_cost > 0 and len(fil_lines) > 1
                 else "")

    count = len(r["warnings"])
    with_warnings = (f", with {count} warning{'s' if count != 1 else ''}"
                     if count else "")

    plate_sections = []
    for plate in r["plates"]:
        objects = ", ".join(esc(o["name"]) for o in plate["objects"]) \
            or "nothing"
        features = "".join(
            f"<li>{esc(fname)}: "
            f"{orca_engine.friendly_duration(secs)}</li>"
            for fname, secs in plate["features"])
        # Without a per-feature breakdown in the file
        # then the section is honestly absent, never an empty list.
        if not features and len(r["plates"]) == 1:
            continue
        heading = (f"<h2>Plate {esc(str(plate['id']))}</h2>"
                   if len(r["plates"]) > 1
                   else "<h2>Where the time goes</h2>")
        intro = (f"<p>Print time "
                 f"{orca_engine.friendly_duration(plate['time_s'])}, "
                 f"printing: {objects}.</p>"
                 if len(r["plates"]) > 1 else "")
        features_html = (f'\n<ul class="summary">{features}</ul>'
                         if features else "")
        plate_sections.append(f"""
{heading}{intro}{features_html}""")

    out = job.output_file()
    out_path = esc(str(out)) if out else "(missing)"
    # The G-code, one link per plate; then the engine's own file when
    # it is a container (.gcode.3mf) rather than the G-code itself.
    links = "".join(
        f'<p><a class="button primary" id="download-gcode-{esc(p)}" '
        f'href="/project/gcode?plate={esc(p)}">Download the G-code'
        + (f" for plate {esc(p)}" if len(plates) > 1 else "")
        + "</a></p>" for p in plates)
    if out and out.suffix.lower() == ".3mf":
        links += ("""
<p><a class="button" id="download-sliced" href="/project/sliced-file">Download as a .gcode.3mf file</a></p>
<p class="hint">The .gcode.3mf file is the same print packed together
with its preview pictures and filament details. Bambu Lab printers and
their software use this kind of file.</p>""")
        if can_send:
            links = "".join(
                f'<p><a class="button primary" id="send-{esc(p)}" '
                f'href="/project/bambuddy?plate={esc(p)}">Send'
                + (f" plate {esc(p)}" if len(plates) > 1 else "")
                + " to Bambuddy</a></p>" for p in plates) + links
    body = f"""
<h1>Sliced and ready to print</h1>
<p>{esc(session.path.name)} sliced without errors, in
{orca_engine.friendly_duration(job.elapsed())}{with_warnings}.</p>
{_engine_warnings_html(r["warnings"])}
{'<h2>Time and filament</h2>' if count else ''}
<ul class="summary">
  <li>Estimated print time:
      {orca_engine.friendly_duration(r['total_time_s'])}</li>
  <li>Filament used: {r['total_grams']:.1f} g in total</li>
  {''.join(fil_lines)}
  {cost_note}
</ul>
{''.join(plate_sections)}
<h2>Look at the sliced result</h2>
<p><a class="button" href="/project/preview">Sliced preview - the
print layer by layer, in words and as a picture</a></p>
<h2 id="gcode">The G-code</h2>
{links}
<p>The sliced file is also on the computer running
Orca-Accessible-Wrapper, at: <strong>{out_path}</strong></p>
<p class="hint">Each slice gets its own folder under the project's
sliced folder; the newest {orca_engine.KEEP_RUNS} are kept.</p>
{back}"""
    return page("Sliced and ready to print", body, msg=msg,
                project=session.path.name)


def render_send_problem(session, problem, again="", slice_again=False):
    """Why nothing can be sent to Bambuddy now, and what to do."""
    ways = ""
    if again:
        ways += (f'<a class="button primary" id="check-again" '
                 f'href="{esc(again)}">Check again</a>\n')
    if slice_again:
        ways += ('<a class="button primary" href="/project/slice">Go to the '
                 "Slice page</a>\n")
    body = f"""
<h1>This cannot be sent to Bambuddy now</h1>
<p>{esc(problem)}</p>
<p>Nothing was sent.</p>
<p>{ways}<a class="button" href="/project/slice-report">Back to the slice
report</a></p>
<p><a href="/bambuddy">Bambuddy's address and API key</a></p>"""
    return page("This cannot be sent to Bambuddy now", body,
                project=session.path.name)


def render_send_printers(session, plate, printers, msg=None):
    """Which one, when Bambuddy has several printers of the right model."""
    radios = "".join(
        '<label class="radio-row"><input type="radio" name="printer" '
        f'value="{p["id"]}" required> {esc(p["name"])}</label>'
        for p in printers)
    body = f"""
<h1>Send to Bambuddy</h1>
<form method="get" action="/project/bambuddy">
<input type="hidden" name="plate" value="{esc(plate)}">
<fieldset>
  <legend>Which printer is this print for?</legend>
  {radios}
</fieldset>
<p><button class="primary" id="btn-send-printer">Continue</button></p>
</form>
<p><a href="/project/slice-report">Back to the slice report</a></p>"""
    return page("Send to Bambuddy", body, msg=msg, project=session.path.name)


def render_send(session, token, send, chosen, missing=(), msg=None):
    """What will be sent, where each filament comes from, and the two
    buttons. send: see server._get_send. chosen: {filament: place id};
    missing: the filaments that still need a choice."""
    plate, printer, status = send["plate"], send["printer"], send["status"]
    notes = []
    nozzle = send_print.other_nozzle(plate, status)
    if nozzle:
        notes.append(f"The printer reports a {nozzle} mm nozzle, but the "
                     f"file is for {plate['nozzle']} mm.")
    if status.get("state") in ("RUNNING", "PAUSE", "PREPARE", "SLICING"):
        notes.append("The printer is busy with another print now.")
    if status.get("awaiting_plate_clear"):
        notes.append("Bambuddy is waiting for you to confirm that the plate "
                     "has been cleared.")
    count = len(send["job"].report["warnings"])
    if count:
        notes.append(f"OrcaSlicer gave {count} "
                     f"warning{'s' if count != 1 else ''} for this file. "
                     "The slice report has the text.")
    if session.pending:
        notes.append("You have changes that are not saved. They are not in "
                     "this file.")
    notes_html = ('<h2>Please note</h2>\n<ul class="warnings">' + "".join(
        f"<li>{esc(n)}</li>" for n in notes) + "</ul>") if notes else ""

    rows = []
    for f in plate["filaments"]:
        n = f["slot"]
        picked = chosen.get(n)
        options = [] if picked is not None else [
            '<option value="">Choose where it comes from</option>']
        for place in send["places"]:
            differs = send_print.compare(f, place)
            text = (f"{place['label']}: {place['holds']}"
                    + (f" ({differs})" if differs else ""))
            selected = " selected" if place["id"] == picked else ""
            options.append(f'<option value="{place["id"]}"{selected}>'
                           f"{esc(text)}</option>")
        wants = send_print.spool_words(f["material"], f["colour"])
        problem = ("Choose where this filament comes from."
                   if n in missing else "")
        wrong = ((' aria-invalid="true"'
                  + (" autofocus" if n == missing[0] else ""))
                 if problem else "")
        rows.append(f"""
<div class="setting-row">
  <label for="filament-{n}">Filament {n} comes from</label>
  <p class="error" id="problem-{n}">{esc(problem)}</p>
  <p class="hint" id="note-{n}">The file wants {esc(wants or "a filament")}
  here{esc(f", {f['name']}" if f["name"] else "")}, {f["grams"]:.1f} g.</p>
  <select id="filament-{n}" name="filament-{n}" required
   aria-describedby="problem-{n} note-{n}"{wrong}>{"".join(options)}</select>
</div>""")
    bed = (f"\n  <li>Build plate: {esc(plate['bed'])}</li>"
           if plate["bed"] else "")
    body = f"""
<h1>Send to Bambuddy</h1>
<p>Nothing has been sent yet. Check this first.</p>
<ul class="summary">
  <li>File: {esc(send["name"])}</li>
  <li>Printer: {esc(printer["name"])}, {esc(printer["model"])}</li>
  <li>Plate: {esc(str(plate["shown"]))}</li>{bed}
  <li>Print time: {orca_engine.friendly_duration(plate["time_s"])}</li>
  <li>Filament: {plate["grams"]:.1f} g</li>
</ul>
{notes_html}
<form method="post" action="/project/bambuddy"
 data-busy="Sending to Bambuddy. This can take a minute.">
<input type="hidden" name="token" value="{esc(token)}">
<h2>Where the filament comes from</h2>
<p>Each list says what Bambuddy reports as loaded. A slot of the right
material is chosen already if there is one. You can choose any other.</p>
{"".join(rows)}
<p><a href="{esc(send["again"])}">Ask Bambuddy again what is loaded</a></p>
<h2>Send</h2>
<p id="send-note">Send and print can start the printer at once, so its plate
must be empty. Send and wait in the queue starts nothing until you start it
in Bambuddy.</p>
<p><button class="primary" id="btn-send-wait" name="action" value="wait"
 aria-describedby="send-note">Send and wait in the queue</button>
<button id="btn-send-print" name="action" value="print"
 aria-describedby="send-note">Send and print</button></p>
</form>
<p><a href="/project/slice-report">Back to the slice report</a></p>"""
    return page("Send to Bambuddy", body, msg=msg, project=session.path.name)


def _minutes_words(minutes):
    if minutes is None:
        return ""
    return orca_engine.friendly_duration(minutes * 60)


def layer_sentence(facts, number):
    """One layer's facts in a sentence - the same words preview.js
    speaks when the slider moves, so both audiences read one text."""
    layer = facts["layers"][number - 1]
    text = (f"Layer {number} of {facts['layer_count']}, top at "
            f"{layer['z']:g} mm, {layer['height']:g} mm thick.")
    if layer.get("start_min") is not None:
        if layer["start_min"] == 0:
            text += " Starts at the beginning of the print."
        else:
            text += (f" Starts about {_minutes_words(layer['start_min'])} "
                     "into the print.")
    text += (f" {layer['segments']} moves: "
             f"{toolpath.friendly_mm(layer['extrusion_mm'])} of extrusion")
    if layer["features"]:
        text += " - " + ", ".join(
            f"{f['name'].lower()} {toolpath.friendly_mm(f['mm'])}"
            for f in layer["features"])
    text += f"; {toolpath.friendly_mm(layer['travel_mm'])} of travel."
    return text


def render_preview(session, entry, plates, layer_query="", msg=None,
                   sliced_name=""):
    """The sliced preview page (Phase V).

    Three states of the parse: working (the page refreshes itself
    every two seconds, no JavaScript needed), failed (the reason in
    words), ready. Ready: the facts first - layers, heights, where
    the filament goes, per layer on request - then the picture, a
    mirror of those facts with real controls (slider, number field,
    one checkbox per feature, view buttons); the canvas is hidden
    from screen readers.
    """
    name = esc(session.path.name)
    back = """
<p><a class="button" href="/project/slice-report">Back to the slice
report</a> <a class="button" href="/project/quality">Back to
editing</a></p>"""
    plate = entry["plate"]
    plate_links = ""
    if len(plates) > 1:
        items = "".join(
            f'<li><a href="/project/preview?plate={esc(p)}"'
            + (' aria-current="page"' if p == plate else "")
            + f">Plate {esc(p)}</a></li>" for p in plates)
        plate_links = (f"<p>This sliced file holds {len(plates)} plates; "
                       f"showing plate {esc(plate)}.</p>"
                       f'<nav aria-label="Plates in the sliced file">'
                       f'<ul class="tabs">{items}</ul></nav>')

    if entry["status"] == "working":
        body = f"""
<h1>Preparing the sliced preview</h1>
<p>Orca-Accessible-Wrapper is reading the G-code of {esc(sliced_name)} (plate
{esc(plate)}) to count its layers and see where every move goes. A
small print takes a few seconds; this page refreshes itself and shows
the facts as soon as they are ready.</p>
<p aria-live="polite">Still reading. This page checks again every two
seconds.</p>
<p><a class="button" href="/project/preview?plate={esc(plate)}">Check
now</a></p>
{back}"""
        return page("Preparing the sliced preview", body, msg=msg,
                    project=session.path.name,
                    head='\n<meta http-equiv="refresh" content="2">')

    if entry["status"] != "ready":
        body = f"""
<h1>The sliced preview could not be prepared</h1>
<p>The sliced file {esc(sliced_name)} could not be read back:
<strong>{esc(entry['error'])}</strong></p>
<p>The print itself is not affected - the file is what the slicer
wrote, and the slice report still stands.</p>
{back}"""
        return page("Sliced preview", body, msg=msg,
                    project=session.path.name)

    f = entry["facts"]
    n_layers = f["layer_count"]
    try:
        chosen = int(layer_query)
    except (TypeError, ValueError):
        chosen = n_layers
    chosen = max(1, min(n_layers, chosen))
    heights = ", ".join(f"{h:g}" for h in f["layer_heights"])
    time_line = ""
    if f.get("total_min"):
        time_line = (f"<li>The whole print takes about "
                     f"{_minutes_words(f['total_min'])} (the engine's "
                     "own estimate, written into the G-code).</li>")
    totals = "".join(
        f"<li>{esc(t['name'])}: {toolpath.friendly_mm(t['mm'])}</li>"
        for t in f["totals"])
    travel_note = ("" if f.get("travel_drawn", True) else
                   " Travel moves are left out of the picture on this "
                   "big print (they are still counted here).")
    kinds_present = {t["kind"] for t in f["totals"]}
    kind_boxes = "".join(
        f'<label class="radio-row"><input type="checkbox" '
        f'class="kind-toggle" value="{esc(k["kind"])}" checked> '
        f'<span class="swatch" style="background:{esc(k["colour"])}" '
        f'aria-hidden="true"></span>{esc(k["name"])}</label>'
        for k in f["kinds"] if k["kind"] in kinds_present)
    body = f"""
<h1>Sliced preview - {name}</h1>
<p>What the slicer made of your project, read back from the sliced
file {esc(sliced_name)}: the layers, and what each one is made of.
The picture further down is a mirror of these facts, nothing more.
{esc(travel_note)}</p>
{plate_links}
<h2>The print in numbers</h2>
<ul class="summary">
  <li>{n_layers} layers, the top one ending at {f['top_z']:g} mm.</li>
  <li>First layer {f['first_layer_height']:g} mm; layer heights used:
      {esc(heights)} mm.</li>
  {time_line}
  <li>{toolpath.friendly_mm(f['extrusion_mm'])} of extrusion paths in
      total; {toolpath.friendly_mm(f['travel_mm'])} of travel.</li>
</ul>
<h3>Where the filament goes</h3>
<ul class="summary">{totals}</ul>
<h2 id="layers-heading">Layer by layer</h2>
<form method="get" action="/project/preview" class="layer-controls">
  <input type="hidden" name="plate" value="{esc(plate)}">
  <div class="row">
    <label for="layer-number">Layer number (1 to {n_layers})</label>
    <input type="number" id="layer-number" name="layer" min="1"
           max="{n_layers}" value="{chosen}">
    <button id="btn-show-layer">Show this layer</button>
  </div>
</form>
<p id="layer-facts" aria-live="polite">{esc(layer_sentence(f, chosen))}</p>
<section class="view-panel" id="preview-panel" aria-labelledby="preview-heading"
         data-plate="{esc(plate)}">
  <h2 id="preview-heading">The picture</h2>
  <p class="view-note">Every layer from the bottom up to the chosen one,
  each move coloured by what it is. The slider and the layer number
  above are the same control; the checkboxes hide or show kinds of
  moves.</p>
  <div class="layer-controls">
    <label for="layer-slider">Layers shown, from the bottom up to
    layer</label>
    <input type="range" id="layer-slider" min="1" max="{n_layers}"
           value="{chosen}" step="1">
    <label class="radio-row"><input type="checkbox" id="show-travel">
    Show travel moves (the nozzle moving without extruding)</label>
    <fieldset>
      <legend>Kinds of moves shown</legend>
      {kind_boxes}
    </fieldset>
  </div>
  <div class="view-toolbar">
    <button type="button" id="preview-fit">Fit to the print</button>
    <button type="button" id="preview-top">From above</button>
    <button type="button" id="preview-front">From the front</button>
    <button type="button" id="preview-angle">From the front left</button>
    <button type="button" id="preview-zoom-in">Zoom in</button>
    <button type="button" id="preview-zoom-out">Zoom out</button>
  </div>
  <div class="view-stage" id="preview-stage" aria-hidden="true"></div>
  <p class="view-status" id="preview-status" role="status"></p>
  <p class="view-note">With a mouse: drag to turn the view, wheel to
  zoom, right-drag to slide.</p>
</section>
{back}"""
    return page(f"Sliced preview - {session.path.name}", body, msg=msg,
                project=session.path.name, wide=True,
                scripts=("three.min.js", "preview.js"))
