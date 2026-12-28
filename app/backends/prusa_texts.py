"""backends.prusa_texts - what the UI says about PrusaSlicer.

Part 5 of the backend interface for PrusaSlicer. The shortcuts are
PrusaSlicer's documented defaults (File menu: Import STL/3MF/STEP/OBJ
Ctrl+I, Save Project Ctrl+S, Save Project as Ctrl+Alt+S; Slice now
Ctrl+R; Export G-code Ctrl+G; Send G-code to print host Ctrl+Shift+G).
None of them has been judged under NVDA on this machine yet, and
PrusaSlicer's own GUI is a wxWidgets application whose main window
is partly readable - that verdict is Edis's (manual Part 4f).
"""

SHORTCUTS = {
    "import": "Ctrl+I",
    "save_project_as": "Ctrl+Alt+S",
}

EXE_EXAMPLE = "C:\\Program Files\\Prusa3D\\PrusaSlicer\\prusa-slicer.exe"


def limits_body_html(name):
    return f"""
<p>Orca-Accessible-Wrapper works on the text inside a saved project file. A few
things in a {name} project are not stored as text, so no text
tool - Orca-Accessible-Wrapper included - can edit them. This page lists them
honestly, each with its practical workaround.</p>

<h2>Painted-on supports, seams and colours</h2>
<p>Painting tools store their strokes as per-triangle data on the
mesh itself. There is no text to edit. Workarounds: the per-object
settings page and the Support tab cover almost everything support
painting is used for, and the seam position setting (Quality tab)
chooses nearest, aligned, rear or random without painting.</p>

<h2>Several copies of one object</h2>
<p>{name} can print an object several times from one mesh
(instances). Orca-Accessible-Wrapper reads and moves the first copy; the others
keep their saved places. Turn extra copies into separate objects in
{name} if each needs its own placement here.</p>

<h2>Variable layer height</h2>
<p>A layer-height profile painted along the object's height is stored
as numbers on the object, not as a setting. The plain layer height
setting (Quality tab) still applies everywhere else.</p>

<h2>Shapes themselves</h2>
<p>Orca-Accessible-Wrapper moves, rotates, scales and arranges objects, but it
does not sculpt or repair meshes. Model fixing belongs in the design
tool that made the model.</p>
"""
