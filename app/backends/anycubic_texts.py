"""backends.anycubic_texts - what the UI says about Anycubic Slicer Next.

An Orca fork with Orca's menus; shortcuts are the family defaults
(Import Ctrl+I, Save project as Ctrl+Shift+S, Slice plate Ctrl+R,
send Ctrl+Shift+G). Documented defaults, not judged under NVDA here -
and Edis owns no Anycubic printer, so this slicer is verified to
slicing only (docs\\multi-slicer-plan.md, Phase 5).
"""

SHORTCUTS = {
    "import": "Ctrl+I",
    "save_project_as": "Ctrl+Shift+S",
}

EXE_EXAMPLE = "C:\\Program Files\\AnycubicSlicerNext\\AnycubicSlicerNext.exe"

# The build plate types Anycubic Slicer Next's engine honours, as
# (curr_bed_type value, words, the filament's bed temperature key).
# Verified 2026-12-05 by slicing with each value and reading the bed
# temperature from the G-code; any other name is quietly sliced as the
# project's own plate, so only these are offered.
BED_TYPES = (
    ("Textured PEI Plate", "Textured PEI plate", "textured_plate_temp"),
    ("High Temp Plate", "Smooth PEI plate (High Temp plate)",
     "hot_plate_temp"),
    ("Supertack Plate", "Cool Plate SuperTack", "supertack_plate_temp"),
    ("Cool Plate", "Cool plate", "cool_plate_temp"),
    ("Textured Cool Plate", "Textured cool plate",
     "textured_cool_plate_temp"),
    ("Engineering Plate", "Engineering plate", "eng_plate_temp"),
)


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
painting is used for; the seam position setting chooses nearest,
aligned, back or random without painting.</p>

<h2>Not tested on an Anycubic printer yet</h2>
<p>Orca-Accessible-Wrapper builds, edits and slices {name} projects, and the
sliced file is a complete printable job - but no print has been run
from it yet, because no Anycubic printer has been tested.</p>

<h2>Which plate gets sliced</h2>
<p>A multi-plate project does not record a chosen plate in the file;
the Slice page asks which one to slice.</p>

<h2>Shapes themselves</h2>
<p>Orca-Accessible-Wrapper moves, rotates, scales and arranges objects, but it
does not sculpt or repair meshes. Model fixing belongs in the design
tool that made the model.</p>
"""
