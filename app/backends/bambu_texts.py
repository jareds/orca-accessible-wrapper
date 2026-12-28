"""backends.bambu_texts - what the UI says about Bambu Studio's GUI.

Part 5 of the backend interface: the keyboard shortcuts and the
sentences that describe THIS slicer's own observed behaviour (the
fresh-project quirk of a sliced file, the second-window behaviour,
the printer preselected in the send dialog - all verified hands-on,
see docs\\test-results.md 2026-08-31). webui composes its pages from
these; a future backend ships its own module with the same names.

Functions return small HTML snippets: fixed sentences with <kbd>
markup, plus the slicer's display name already escaped by the caller.
Nothing user-typed ever flows through here.
"""

# The slicer's own keyboard shortcuts, spoken in the guided flow.
SHORTCUTS = {
    "import": "Ctrl+I",           # Import model file(s)
    "save_project_as": "Ctrl+Shift+S",
}

# The build plate types this slicer's engine really honours, as
# (curr_bed_type value, words, the filament's bed temperature key).
# Verified 2026-12-05 by slicing with each value and reading the bed
# temperature from the G-code: any other name is silently sliced as a
# Cool Plate, so only these are ever offered.
BED_TYPES = (
    ("Textured PEI Plate", "Textured PEI plate", "textured_plate_temp"),
    ("High Temp Plate", "Smooth PEI plate (High Temp plate)",
     "hot_plate_temp"),
    ("Supertack Plate", "Cool Plate SuperTack", "supertack_plate_temp"),
    ("Cool Plate", "Cool plate", "cool_plate_temp"),
    ("Engineering Plate", "Engineering plate", "eng_plate_temp"),
)

# Shown on the setup page as the path example.
EXE_EXAMPLE = "C:\\Program Files\\Bambu Studio\\bambu-studio.exe"


def limits_body_html(name):
    """The honest-limits page's sections - per-slicer facts."""
    return f"""
<p>Orca-Accessible-Wrapper works on the text inside a saved project file. A few
things in a {name} project are not stored as text, so no text
tool - Orca-Accessible-Wrapper included - can edit them. This page lists them
honestly, each with its practical workaround.</p>

<h2>Painted-on supports, seams and colours</h2>
<p>Studio's painting tools (support painting, seam painting, colour
painting) store their strokes as per-triangle binary data on the mesh
itself. There is no text to edit.</p>
<p>Workarounds: for supports, the per-object settings page and the
Support tab cover almost everything painting is used for - enable
supports for one object only, restrict them to the build plate, or
change the overhang angle threshold. For seams, the seam position
setting (Quality tab) chooses nearest, aligned, back or random without
any painting. True painted multi-colour needs Studio's GUI; if a
sighted helper paints once and saves, Orca-Accessible-Wrapper can still edit
everything else in that project afterwards without disturbing the
painting.</p>
<p>Multi-colour without any painting at all: a model designed in
OpenSCAD can be exported as a multi-coloured 3MF that {name}
reads - wrap each colour's geometry in a color() call and export with
the manifold backend. The colours come from the design itself, no
mouse work anywhere, and Studio maps them to filaments. Fully
screen-reader-doable from start to finish.</p>

<h2>Real AMS filament colours</h2>
<p>The colours stored in the project are display-only. The colours that
actually print come from the AMS units, synced inside {name}.
Orca-Accessible-Wrapper edits which of the project's filaments each object uses -
that part is real - but which AMS slot feeds each filament is decided
when the print is started, so filament 1 here can print from AMS slot
3.</p>

<h2>Which plate gets sliced</h2>
<p>A multi-plate project does not record a chosen plate in the file;
the Slice page asks which one to slice.</p>

<h2>Shapes themselves</h2>
<p>Orca-Accessible-Wrapper moves, rotates, scales and arranges objects, but it does
not sculpt or repair meshes. Model fixing belongs in the design tool
that made the model.</p>
"""
