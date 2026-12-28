"""backends.orca_texts - what the UI says about OrcaSlicer.

OrcaSlicer is Bambu Studio's sibling: the same menus and the same
default shortcuts (Import Ctrl+I, Save project as Ctrl+Shift+S,
Slice plate Ctrl+R, Print plate / send Ctrl+Shift+G). Documented
defaults, not yet judged under NVDA on this machine (Edis's verdict,
manual Part 4g).
"""

SHORTCUTS = {
    "import": "Ctrl+I",
    "save_project_as": "Ctrl+Shift+S",
}

EXE_EXAMPLE = "C:\\Program Files\\OrcaSlicer\\orca-slicer.exe"

# The build plate types OrcaSlicer's engine honours, as (curr_bed_type
# value, words, the filament's bed temperature key). Verified
# 2026-12-05 by slicing with each value and reading the bed
# temperature from the G-code; any other name is sliced as a Cool
# Plate without a word, so only these are offered.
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

<h2>Projects saved by Bambu Studio</h2>
<p>{name} refuses project files saved by a newer Bambu Studio ("file
version not supported"), and a Bambu 2.8 project can carry values
{name} does not know. Start jobs for {name} here from a model file,
or save them from {name} itself.</p>

<h2>Which plate gets sliced</h2>
<p>A multi-plate project does not record a chosen plate in the file;
the Slice page asks which one to slice.</p>

<h2>Shapes themselves</h2>
<p>Orca-Accessible-Wrapper moves, rotates, scales and arranges objects, but it
does not sculpt or repair meshes. Model fixing belongs in the design
tool that made the model.</p>
"""
