"""settings_catalog.py - plain-language knowledge about slicer settings.

Two jobs:

1. The CURATED TABS: for the most-used settings, we know a friendly name,
   a one-line explanation, a unit, and the right control type (checkbox,
   number field, dropdown with its options). These fill the tabs, each
   on the tab where OrcaSlicer has the setting.

2. TYPE INFERENCE for the "All settings" view: every key in the project
   must be editable, including the ~500 we have no curated entry for.
   Values in a Bambu project are all strings ("0"/"1" for booleans,
   "15%" for percentages) or lists of strings (one value per filament
   slot). We render a checkbox only for keys we positively know are
   booleans; everything else gets a text field showing the exact current
   value - safe for any format the slicer uses.

A curated entry is skipped at render time if its key does not exist in
the open project, so the catalog can never break on a different printer
profile or slicer version.
"""

import json
from pathlib import Path

# ------------------------------------------------------------ curated tabs

# Each entry: (key, label, help, unit, control, options)
#   control: "number" | "text" | "checkbox" | "select"
#   options: list of (value, shown_text) for "select", else None.

# The select options hold every value OrcaSlicer offers for the setting:
# one that is missing here cannot be chosen anywhere in the program.
# Settings with choices that are not on a tab get theirs from choices_for.
# tests/test_orca_choices.py compares them with OrcaSlicer's own lists.

QUALITY = [
    ("layer_height", "Layer height",
     "How thick each printed layer is. Smaller is finer and slower.",
     "mm", "number", None),
    ("initial_layer_print_height", "First layer height",
     "Thickness of the very first layer. A little thicker grips the "
     "plate better.", "mm", "number", None),
    ("seam_position", "Seam position",
     "Where each layer's start point (the visible seam) is placed.",
     None, "select",
     [("nearest", "Nearest - fastest"),
      ("aligned", "Aligned - one straight seam line"),
      ("aligned_back", "Aligned back - one seam line, kept to the back"),
      ("back", "Back of the model"),
      ("random", "Random - scattered, least visible line")]),
    ("ironing_type", "Ironing",
     "Smooths top surfaces by going over them again with the hot nozzle.",
     None, "select",
     [("no ironing", "Off"),
      ("top", "All top surfaces"),
      ("topmost", "Topmost surface only"),
      ("solid", "All solid surfaces")]),
    ("line_width", "Default line width",
     "Width of one printed line. Usually near the nozzle size.",
     "mm", "number", None),
    ("outer_wall_line_width", "Outer wall line width",
     "Line width for the visible outside walls.", "mm", "number", None),
    ("inner_wall_line_width", "Inner wall line width",
     "Line width for the hidden inner walls.", "mm", "number", None),
    ("top_surface_line_width", "Top surface line width",
     "Line width for the visible top layers.", "mm", "number", None),
    ("initial_layer_line_width", "First layer line width",
     "A wider first layer grips the plate better.", "mm", "number", None),
    ("elefant_foot_compensation", "Elephant foot compensation",
     "Shrinks the first layer inward to cancel the squashed-out bulge.",
     "mm", "number", None),
    ("precise_outer_wall", "Precise wall",
     "Prioritises exact outer wall dimensions over strength between "
     "walls.", None, "checkbox", None),
    ("wall_generator", "Wall generator",
     "Arachne varies line widths for thin features; Classic keeps them "
     "fixed.", None, "select",
     [("classic", "Classic - fixed line widths"),
      ("arachne", "Arachne - adaptive, better thin walls")]),
    ("only_one_wall_top", "Single wall on top surfaces",
     "Uses one wall on top layers so more area gets smooth infill.",
     None, "checkbox", None),
    # The next five sit together on Bambu Studio's own Quality tab, in
    # this order (screenshot-verified 2026-08-26) - keep them together.
    ("only_one_wall_first_layer", "Only one wall on first layer",
     "Uses only one wall on the first layer of the model.",
     None, "checkbox", None),
    ("smooth_speed_discontinuity_area", "Smooth speed discontinuity area",
     "Smooths out sudden speed changes between areas printed at "
     "different speeds.", None, "checkbox", None),
    ("smooth_coefficient", "Smooth coefficient",
     "How strongly speed discontinuities are smoothed. Bigger smooths "
     "more.", None, "number", None),
    ("reduce_crossing_wall", "Avoid crossing walls",
     "Routes travel moves around walls instead of across them, reducing "
     "surface scars.", None, "checkbox", None),
    ("max_travel_detour_distance", "Avoid crossing walls - max detour "
     "length",
     "The longest detour a travel move may take to avoid crossing a "
     "wall. 0 means no limit. A plain number is millimetres; add % for "
     "a percentage of the direct path.", "mm or %", "text", None),
    ("thick_bridges", "Thick bridges",
     "Prints bridges with thicker lines - more sag resistance, rougher "
     "look.", None, "checkbox", None),
    ("bridge_flow", "Bridge flow",
     "How much plastic is pushed while bridging. Less means less sag.",
     "ratio, 1 is normal", "number", None),
    ("xy_hole_compensation", "Hole size compensation",
     "Grows (positive) or shrinks (negative) holes in the X-Y plane.",
     "mm", "number", None),
    ("xy_contour_compensation", "Contour size compensation",
     "Grows or shrinks the outside contour in the X-Y plane.",
     "mm", "number", None),
    ("resolution", "Model resolution",
     "Detail size below which the slicer simplifies the model.",
     "mm", "number", None),
]

SURFACE_PATTERNS = [
    ("monotonic", "Monotonic - smoothest, default"),
    ("monotonicline", "Monotonic lines"),
    ("rectilinear", "Rectilinear"),
    ("alignedrectilinear", "Aligned rectilinear - every layer in the "
     "same direction"),
    ("concentric", "Concentric"),
    ("spiralinset", "Spiral inset - concentric as one continuous line"),
    ("hilbertcurve", "Hilbert curve - decorative, slow"),
    ("archimedeanchords", "Archimedean chords - a spiral"),
    ("octagramspiral", "Octagram spiral - decorative star, slow"),
]

STRENGTH = [
    ("wall_loops", "Wall count",
     "Number of outline walls around each layer. More walls, more "
     "strength.", "walls", "number", None),
    ("detect_thin_wall", "Detect thin walls",
     "Prints walls thinner than a normal line where the model needs "
     "them.", None, "checkbox", None),
    ("top_shell_layers", "Top shell layers",
     "Solid layers closing the top of the model.", "layers", "number", None),
    ("bottom_shell_layers", "Bottom shell layers",
     "Solid layers under the model.", "layers", "number", None),
    ("sparse_infill_density", "Infill density",
     "How much of the inside is filled. 15% suits most prints; more adds "
     "strength and weight. At 100% the inside is solid and the infill "
     "pattern is not used.", "percent, e.g. 15%", "text", None),
    ("sparse_infill_pattern", "Infill pattern",
     "The shape the inside filling is printed in, below 100% density.",
     None, "select",
     [("grid", "Grid - fast, strong, default"),
      ("gyroid", "Gyroid - strong in all directions"),
      ("cubic", "Cubic"),
      ("triangles", "Triangles"),
      ("tri-hexagon", "Tri-hexagon"),
      ("honeycomb", "Honeycomb - strong, slow"),
      ("3dhoneycomb", "3D honeycomb - squares and octagons that change "
       "with height"),
      ("lateral-honeycomb", "Lateral honeycomb - for light parts such as "
       "wings"),
      ("lateral-lattice", "Lateral lattice - flexible, low strength"),
      ("adaptivecubic", "Adaptive cubic - saves material"),
      ("quartercubic", "Quarter cubic - cubic with extra divisions"),
      ("supportcubic", "Support cubic - fastest, weak"),
      ("crosshatch", "Crosshatch - quiet, good for LIDAR"),
      ("tpmsd", "TPMS-D - strong in all directions, quicker to slice than "
       "gyroid"),
      ("tpmsfk", "TPMS-FK - bone-like, absorbs shocks"),
      ("lightning", "Lightning - minimal, only supports top"),
      ("line", "Lines"),
      ("rectilinear", "Rectilinear"),
      ("alignedrectilinear", "Aligned rectilinear - every layer in the "
       "same direction"),
      ("zigzag", "Zig zag - like rectilinear, the same on every layer"),
      ("crosszag", "Cross zag - zig zag, shifted a little on each layer"),
      ("lockedzag", "Locked zag - zig zag with a denser skin"),
      ("concentric", "Concentric"),
      ("hilbertcurve", "Hilbert curve - decorative, very slow"),
      ("archimedeanchords", "Archimedean chords - a spiral, low strength"),
      ("octagramspiral", "Octagram spiral - decorative star, slow, low "
       "strength")]),
    ("infill_direction", "Infill direction",
     "Angle the infill lines are printed at.", "degrees", "number", None),
    ("infill_wall_overlap", "Infill-wall overlap",
     "How far infill overlaps the walls so they bond.",
     "percent, e.g. 15%", "text", None),
    ("top_surface_pattern", "Top surface pattern",
     "Line pattern of the visible top layers.", None, "select",
     SURFACE_PATTERNS),
    ("bottom_surface_pattern", "Bottom surface pattern",
     "Line pattern of the bottom layers.", None, "select",
     SURFACE_PATTERNS),
    ("minimum_sparse_infill_area", "Minimum infill area",
     "Areas smaller than this become solid instead of sparse infill.",
     "square mm", "number", None),
]

SUPPORT = [
    ("enable_support", "Enable supports",
     "Print support structures under overhangs.", None, "checkbox", None),
    ("support_type", "Support type",
     "Tree supports touch less of the model and are easier to remove.",
     None, "select",
     [("normal(auto)", "Normal, automatic"),
      ("tree(auto)", "Tree, automatic"),
      ("normal(manual)", "Normal, manual paint-on only"),
      ("tree(manual)", "Tree, manual paint-on only")]),
    ("support_threshold_angle", "Overhang angle threshold",
     "Overhangs steeper than this angle get supported.",
     "degrees", "number", None),
    ("support_on_build_plate_only", "Supports from build plate only",
     "Never grow supports on top of the model itself.",
     None, "checkbox", None),
    ("support_top_z_distance", "Support top gap",
     "Gap between supports and the model above them. Bigger removes "
     "easier, smaller supports better.", "mm", "number", None),
    ("tree_support_branch_diameter", "Tree support branch thickness",
     "Diameter of tree support branches. Thicker is sturdier.",
     "mm", "number", None),
    ("tree_support_branch_angle", "Tree support branch angle",
     "How far branches may lean while growing.", "degrees", "number", None),
    ("tree_support_wall_count", "Tree support wall count",
     "Walls of each tree branch. More walls, sturdier trees.",
     "walls", "number", None),
    ("support_interface_top_layers", "Support interface layers",
     "Dense layers between supports and the model for a cleaner "
     "underside.", "layers", "number", None),
    ("support_interface_bottom_layers", "Support interface bottom layers",
     "Dense layers where supports stand on the model.",
     "layers", "number", None),
    ("support_filament", "Support filament",
     "Which project filament prints the support body. 0 means the "
     "default.", "filament number", "number", None),
    ("support_interface_filament", "Support interface filament",
     "Which filament prints the dense interface layers. 0 means the "
     "default.", "filament number", "number", None),
    ("support_base_pattern", "Support pattern",
     "Line pattern of normal support bodies.", None, "select",
     [("default", "Default"),
      ("rectilinear", "Rectilinear"),
      ("rectilinear-grid", "Rectilinear grid"),
      ("honeycomb", "Honeycomb"),
      ("lightning", "Lightning - fastest, least material"),
      ("hollow", "Hollow")]),
    ("support_expansion", "Support expansion",
     "Grows each support area outward for sturdier supports.",
     "mm", "number", None),
    ("support_object_xy_distance", "Support to model horizontal gap",
     "Sideways clearance between supports and the model.",
     "mm", "number", None),
    ("tree_support_branch_distance", "Tree support branch spacing",
     "Distance between branch tips where they meet the model.",
     "mm", "number", None),
    ("tree_support_tip_diameter", "Tree support tip thickness",
     "Diameter of the thin branch tips touching the model.",
     "mm", "number", None),
    ("max_bridge_length", "Maximum bridge length",
     "Overhangs bridging further than this get supported anyway.",
     "mm", "number", None),
]

SPEED = [
    ("outer_wall_speed", "Outer wall speed",
     "Printing speed for the visible outside walls. Slower is neater.",
     "mm per second", "number", None),
    ("inner_wall_speed", "Inner wall speed",
     "Speed for the hidden inner walls.", "mm per second", "number", None),
    ("sparse_infill_speed", "Infill speed",
     "Speed for the inside filling.", "mm per second", "number", None),
    ("internal_solid_infill_speed", "Solid infill speed",
     "Speed for solid filled layers.", "mm per second", "number", None),
    ("top_surface_speed", "Top surface speed",
     "Speed for the visible top layers. Slower is smoother.",
     "mm per second", "number", None),
    ("initial_layer_speed", "First layer speed",
     "Speed for the first layer. Slow means good plate grip.",
     "mm per second", "number", None),
    ("bridge_speed", "Bridging speed",
     "Speed when printing across open air.", "mm per second", "number", None),
    ("gap_infill_speed", "Gap infill speed",
     "Speed for filling thin gaps.", "mm per second", "number", None),
    ("travel_speed", "Travel speed",
     "Speed when moving without printing.", "mm per second", "number", None),
    ("default_acceleration", "Acceleration",
     "How fast the printer changes speed. Lower can reduce ringing "
     "marks.", "mm per second squared", "number", None),
    ("outer_wall_acceleration", "Outer wall acceleration",
     "Acceleration for the visible walls. Lower means cleaner surfaces.",
     "mm per second squared", "number", None),
    ("initial_layer_acceleration", "First layer acceleration",
     "Gentle acceleration for a well-stuck first layer.",
     "mm per second squared", "number", None),
    ("travel_acceleration", "Travel acceleration",
     "Acceleration for non-printing moves.",
     "mm per second squared", "number", None),
    ("enable_overhang_speed", "Slow down overhangs",
     "Automatically slows printing on overhanging walls.",
     None, "checkbox", None),
    ("small_perimeter_speed", "Small feature speed",
     "Speed for very small loops like holes. Often a percentage of "
     "outer wall speed.", "mm per second or percent", "text", None),
]

ADHESION = [
    ("brim_type", "Brim",
     "A flat ring around the model's first layer for grip.",
     None, "select",
     [("auto_brim", "Automatic"),
      ("outer_only", "Outside edge only"),
      ("inner_only", "Inside holes only"),
      ("outer_and_inner", "Outside and inside"),
      ("brim_ears", "Ears at corners only"),
      ("painted", "Painted - only where ears were painted in OrcaSlicer"),
      ("leading_edge_only", "Leading edge only - for belt printers"),
      ("no_brim", "No brim")]),
    ("brim_width", "Brim width",
     "How wide the brim ring is.", "mm", "number", None),
    ("brim_object_gap", "Brim gap",
     "Small gap between brim and model so it snaps off cleanly.",
     "mm", "number", None),
    ("skirt_loops", "Skirt loops",
     "Loose loops printed around the model to prime the nozzle.",
     "loops", "number", None),
    ("raft_layers", "Raft layers",
     "A thick disposable base under the whole model. 0 means no raft.",
     "layers", "number", None),
    ("skirt_distance", "Skirt distance",
     "Gap between the skirt loops and the model.", "mm", "number", None),
    ("skirt_height", "Skirt height",
     "How many layers tall the skirt is.", "layers", "number", None),
    ("raft_contact_distance", "Raft gap",
     "Gap between the raft and the model so they separate.",
     "mm", "number", None),
    ("raft_expansion", "Raft expansion",
     "How far the raft extends beyond the model.", "mm", "number", None),
]

OTHERS = [
    ("print_sequence", "Print sequence",
     "By layer prints everything together; by object finishes one whole "
     "object before starting the next (objects need clearance).",
     None, "select",
     [("by layer", "By layer - normal"),
      ("by object", "By object - one object at a time")]),
    ("spiral_mode", "Spiral vase mode",
     "Prints the model as one continuous single-walled spiral. Only for "
     "vase-like models.", None, "checkbox", None),
    ("slicing_mode", "Slicing mode",
     "Regular suits almost everything. Even-odd alternates solid and "
     "hollow for special transparency effects; close holes fills "
     "internal cavities.", None, "select",
     [("regular", "Regular - normal"),
      ("even_odd", "Even-odd"),
      ("close_holes", "Close holes")]),
    ("timelapse_type", "Timelapse",
     "How the printer takes timelapse photos. Smooth pauses at a prime "
     "tower for each photo, so it needs one.", None, "select",
     [("0", "Traditional"),
      ("1", "Smooth - needs a prime tower")]),
    ("fuzzy_skin", "Fuzzy skin",
     "Deliberately roughens walls for a textured, fingerprint-hiding "
     "surface.", None, "select",
     [("disabled_fuzzy", "Off"),
      ("none", "Painted only - where it was painted in OrcaSlicer"),
      ("external", "Outside of the model"),
      ("hole", "Holes only"),
      ("all", "Outside of the model and holes"),
      ("allwalls", "All walls, the hidden inner ones too")]),
    ("fuzzy_skin_point_distance", "Fuzzy skin point distance",
     "Distance between the random bumps. Smaller is a denser texture.",
     "mm", "number", None),
    ("fuzzy_skin_thickness", "Fuzzy skin thickness",
     "How far the bumps stick out of the wall.", "mm", "number", None),
    ("exclude_object", "Allow skipping objects",
     "Writes object markers into the G-code so single objects can be "
     "skipped on the printer's screen mid-print.", None, "checkbox", None),
    ("gcode_add_line_number", "Add line numbers to G-code",
     "Numbers every G-code line. Only useful for debugging.",
     None, "checkbox", None),
]

# ----------------------------------------- flushing and prime tower page
#
# These keys are edited on the dedicated "Flushing and prime tower"
# page (linked from the Filaments tab), not on a curated tab. The
# matrix key holds one N x N grid of flush volumes PER EXTRUDER,
# flattened: length = extruders x filaments x filaments, diagonal 0.

FLUSH_MATRIX_KEY = "flush_volumes_matrix"
FLUSH_MULTIPLIER_KEY = "flush_multiplier"

FLUSH_TOGGLES = [
    ("flush_into_infill", "Flush into infill",
     "Uses colour-change waste to print hidden sparse infill instead of "
     "flushing it all into the prime tower."),
    ("flush_into_objects", "Flush into objects",
     "Uses waste inside whole objects whose look does not matter."),
    ("flush_into_support", "Flush into support",
     "Uses waste to print support bodies - their colour is irrelevant."),
]

PRIME_TOWER = [
    ("enable_prime_tower", "Prime tower",
     "A sacrificial tower the nozzle primes on after each filament "
     "change. Needed for clean colours and smooth timelapse.",
     None, "checkbox", None),
    ("prime_tower_width", "Prime tower width",
     "Width of the prime tower.", "mm", "number", None),
    ("prime_tower_brim_width", "Prime tower brim width",
     "Brim around the prime tower. -1 means automatic.",
     "mm, -1 is automatic", "number", None),
]

FLUSHING_PAGE_KEYS = ({FLUSH_MATRIX_KEY, FLUSH_MULTIPLIER_KEY}
                      | {k for k, _l, _h in FLUSH_TOGGLES}
                      | {e[0] for e in PRIME_TOWER})

# Per-filament list settings shown on the Filaments tab, one labelled
# field per filament slot.
FILAMENTS = [
    ("nozzle_temperature", "Nozzle temperature",
     "Printing temperature for this filament.", "degrees C"),
    ("nozzle_temperature_initial_layer", "First layer nozzle temperature",
     "Often a touch hotter for grip.", "degrees C"),
    ("textured_plate_temp", "Bed temperature on the textured PEI plate",
     "Build plate temperature when using the textured plate.", "degrees C"),
    ("hot_plate_temp", "Bed temperature on the smooth hot plate",
     "Build plate temperature when using the smooth high-temperature "
     "plate.", "degrees C"),
    ("fan_max_speed", "Maximum part cooling fan speed",
     "Upper limit for the cooling fan.", "percent"),
    ("fan_min_speed", "Minimum part cooling fan speed",
     "Lower limit for the cooling fan.", "percent"),
    ("filament_flow_ratio", "Flow ratio",
     "Fine-tunes how much plastic is pushed out. 1 is neutral.",
     "ratio, e.g. 0.98"),
    ("filament_max_volumetric_speed", "Maximum volumetric speed",
     "The hard ceiling on how fast this filament can be melted. The "
     "single biggest speed limiter.", "cubic mm per second"),
    ("slow_down_layer_time", "Minimum layer time",
     "Layers faster than this are slowed so the plastic can cool.",
     "seconds"),
    ("close_fan_the_first_x_layers", "Fan off for first layers",
     "Keeps the cooling fan off for this many first layers for grip.",
     "layers"),
    ("overhang_fan_speed", "Overhang fan speed",
     "Fan speed used on overhangs and bridges.", "percent"),
    ("pressure_advance", "Pressure advance",
     "Compensates nozzle pressure for sharper corners.",
     "factor, e.g. 0.02"),
]

TABS = [
    ("quality", "Quality", QUALITY),
    ("strength", "Strength", STRENGTH),
    ("support", "Support", SUPPORT),
    ("speed", "Speed", SPEED),
    ("adhesion", "Adhesion", ADHESION),
    # What matters most of it has its own page, Flushing and prime tower.
    ("multimaterial", "Multimaterial", []),
    ("others", "Others", OTHERS),
]

# ----------------------------------------------------- all-settings typing

# Keys we positively know hold "0"/"1" booleans. Only these get a real
# checkbox in the All settings view; unknown keys stay as text fields so
# a wrong guess can never hide a value.
_CURATED_BY_KEY = {
    e[0]: e for tab in (QUALITY, STRENGTH, SUPPORT, SPEED, ADHESION,
                        OTHERS, PRIME_TOWER)
    for e in tab
}

# ------------------------------------------- settings with fixed choices

# {setting: {value: OrcaSlicer's name for it}}, read from OrcaSlicer's
# source code by scripts/read_orca_choices.py.
ORCA_CHOICES = json.loads(
    Path(__file__).with_name("orca_choices.json")
    .read_text(encoding="utf-8"))["choices"]

# Our own words where OrcaSlicer's name alone says too little. A choice
# that is not here is shown with OrcaSlicer's name.
_CHOICE_WORDS = {
    "support_style": {
        "default": "Default - grid for normal supports, organic for trees",
        "grid": "Grid - normal supports, sturdy",
        "snug": "Snug - normal supports, close to the overhang",
        "organic": "Organic - tree supports, smooth branches",
        "tree_slim": "Tree slim - tree supports, least material",
        "tree_strong": "Tree strong - tree supports",
        "tree_hybrid": "Tree hybrid - tree supports, grid under large "
                       "flat overhangs"},
    "wall_sequence": {
        "inner wall/outer wall": "Inner walls first, then the outer wall",
        "outer wall/inner wall": "Outer wall first, then the inner walls",
        "inner-outer-inner wall": "Inner walls first, then the outer "
                                  "wall, last the inner wall beside it - "
                                  "needs 3 walls"},
    "wall_direction": {"ccw": "Counterclockwise", "cw": "Clockwise"},
    "internal_solid_infill_pattern": dict(SURFACE_PATTERNS),
    "ensure_vertical_shell_thickness": {
        "ensure_critical_only": "Critical only - not for walls",
        "ensure_moderate": "Moderate - heavily sloping surfaces only",
        "ensure_all": "All suitable sloping surfaces"},
    "enable_arc_fitting": {
        "disabled": "Off", "enabled": "On",
        "sparse_infill": "Only for sparse infill"},
    "draft_shield": {"disabled": "Off", "enabled": "On"},
    "gap_fill_target": {
        "topbottom": "Top and bottom surfaces only"},
    "seam_slope_type": {
        "none": "Off", "external": "Outside of the model",
        "all": "Outside of the model and holes"},
    "skirt_type": {
        "combined": "One skirt around everything",
        "perobject": "A skirt around each object"},
    "counterbore_hole_bridging": {
        "none": "Off", "partiallybridge": "Partly bridged",
        "sacrificiallayer": "Sacrificial layer - a full layer across the "
                            "hole"},
    "enable_extra_bridge_layer": {
        "disabled": "Off", "external_bridge_only": "External bridges only",
        "internal_bridge_only": "Internal bridges only",
        "apply_to_all": "All bridges"},
    "dont_filter_internal_bridges": {
        "disabled": "Filter - leave out small internal bridges",
        "limited": "Limited filtering - keep them on heavily slanted "
                   "surfaces",
        "nofilter": "No filtering - keep every internal bridge"},
    "print_order": {
        "default": "Default",
        "as_obj_list": "In the order of the object list",
        "best_of": "Shortest path",
        "snake": "Snake - row by row, back and forth"},
}

# A filament can override some printer settings; this value means that it
# does not.
_FILAMENT_OVERRIDE = "filament_"
_NOT_SET = ("nil", "Not set - the printer's own setting is used")


def choices_for(key):
    """[(value, shown words)] for a setting with fixed choices, or None."""
    own = key in ORCA_CHOICES
    base = key if own else key.removeprefix(_FILAMENT_OVERRIDE)
    choices = ORCA_CHOICES.get(base)
    if not choices:
        return None
    words = _CHOICE_WORDS.get(base, {})
    shown = [(value, words.get(value) or name.strip() or value)
             for value, name in choices.items()]
    return shown if own else [_NOT_SET] + shown


# Every key that already has a curated home (tabs, Filaments, or the
# flushing page), so the per-tab "more settings" lists can exclude them.
CURATED_KEYS = (set(_CURATED_BY_KEY) | {e[0] for e in FILAMENTS}
                | FLUSHING_PAGE_KEYS)

KNOWN_BOOL_KEYS = {
    key for key, *_rest in _CURATED_BY_KEY.values()
    if _CURATED_BY_KEY[key][4] == "checkbox"
} | {
    "enable_prime_tower", "enable_overhang_speed",
    "detect_overhang_wall", "detect_thin_wall", "detect_narrow_internal_solid_infill",
    "reduce_infill_retraction", "only_one_wall_top", "only_one_wall_first_layer",
    "enable_support", "interface_shells", "infill_combination",
    "print_sequence_one_by_one", "scan_first_layer", "slow_down_for_layer_cooling",
    "reduce_fan_stop_start_freq", "activate_air_filtration", "support_critical_regions_only",
    "exclude_object", "gcode_add_line_number", "independent_support_layer_height",
    "flush_into_infill", "flush_into_objects", "flush_into_support",
    "spiral_mode",
}


# Values that other slicers and older versions write, and which of its own
# choices OrcaSlicer takes them for (PrintConfigDef::handle_legacy, 2.5.4).
# Not offered, only explained where a project holds one.
_FOREIGN_VALUES = {
    "curr_bed_type": {"SuperTack Plate": "Supertack Plate"},
    "timelapse_type": {"2": "0"},
    "support_type": {"normal": "normal(manual)", "tree": "tree(manual)",
                     "hybrid(auto)": "tree(auto)"},
    "support_base_pattern": {"none": "hollow"},
    "overhang_fan_threshold": {"5%": "10%"},
    "enable_power_loss_recovery": {"1": "enable", "0": "disable"},
    "enable_arc_fitting": {"1": "enabled", "0": "disabled"},
    # "enabled" is Bambu Studio's; sliced with 2.5.4 on 2026-12-30.
    "ensure_vertical_shell_thickness": {
        "1": "ensure_all", "0": "ensure_moderate", "enabled": "ensure_all"},
    "draft_shield": {"limited": "disabled"},
    "wall_direction": {"auto": "ccw"},
    "filament_map_mode": {"Auto": "Auto For Flush"},
} | {pattern: {"zig-zag": "rectilinear"} for pattern in (
    "sparse_infill_pattern", "top_surface_pattern", "bottom_surface_pattern",
    "internal_solid_infill_pattern", "ironing_pattern",
    "support_ironing_pattern")}


def foreign_value_words(key, value, options):
    """What OrcaSlicer makes of a value it does not offer, or ""."""
    taken_for = _FOREIGN_VALUES.get(key, {}).get(str(value))
    words = dict(options or ()).get(taken_for)
    return f"OrcaSlicer reads it as: {words}" if words else ""


def curated_entry(key):
    """The curated (key,label,help,unit,control,options) or None."""
    return _CURATED_BY_KEY.get(key)


def control_for(key, value):
    """Best accessible control for an arbitrary key in All settings.

    Returns (control, options): "select" where OrcaSlicer has fixed
    choices, "checkbox" only for known booleans, otherwise "text" - which
    safely round-trips every Bambu value format (numbers, percentages,
    expressions, names).
    """
    entry = curated_entry(key)
    if entry:
        control, options = entry[4], entry[5]
        if control == "checkbox" and str(value) not in ("0", "1"):
            return "text", None    # never misrender an odd value
        return control, options
    choices = choices_for(key)
    if choices:
        return "select", choices
    if key in KNOWN_BOOL_KEYS and str(value) in ("0", "1"):
        return "checkbox", None
    return "text", None


# ------------------------------------------ OrcaSlicer's own explanations

# {setting: {"name", "help", "unit"}}, or {"overrides": setting} for a
# filament setting that replaces a printer setting. Read from OrcaSlicer's
# source code by scripts/read_orca_texts.py.
ORCA_TEXTS = json.loads(
    Path(__file__).with_name("orca_texts.json")
    .read_text(encoding="utf-8"))["texts"]

# Many of OrcaSlicer's names rely on the heading they stand under: "Outer
# wall" is a speed, a jerk and a line width. The end of the key says which.
_NAME_ENDINGS = (("_speed", "speed"), ("_acceleration", "acceleration"),
                 ("_jerk", "jerk"), ("_line_width", "line width"))

# Names of our own where that is not enough, or OrcaSlicer has none.
_NAMES = {
    "accel_to_decel_factor": "Acceleration to deceleration factor",
    "activate_air_filtration_during_print": "Air filtration during print",
    "activate_air_filtration_on_completion": "Air filtration after print",
    "additional_cooling_fan_speed": "Auxiliary fan speed",
    "additional_fan_full_speed_layer":
        "Auxiliary fan at full speed from layer",
    "bridge_acceleration": "Bridge acceleration",
    "close_additional_fan_first_x_layers":
        "Auxiliary fan off for the first layers",
    "compatible_printers_condition": "Condition for compatible printers",
    "compatible_prints_condition": "Condition for compatible print profiles",
    "complete_print_exhaust_fan_speed": "Exhaust fan speed after the print",
    "cool_plate_temp": "Bed temperature on the cool plate",
    "cool_plate_temp_initial_layer":
        "First layer bed temperature on the cool plate",
    "during_print_exhaust_fan_speed": "Exhaust fan speed during the print",
    "enforce_support_layers": "Enforced support layers",
    "eng_plate_temp": "Bed temperature on the engineering plate",
    "eng_plate_temp_initial_layer":
        "First layer bed temperature on the engineering plate",
    "extruder_clearance_radius": "Extruder clearance radius",
    "extruder_type": "Extruder type",
    "fan_cooling_layer_time": "Layer time for faster part cooling",
    "fan_speedup_overhangs": "Fan speed-up only for overhangs",
    "filament_change_length": "Filament change length",
    "filament_change_length_nc": "Filament change length, hotend change",
    "filament_colour": "Filament colour",
    "filament_cost": "Filament price",
    "filament_density": "Filament density",
    "filament_diameter": "Filament diameter",
    "filament_end_gcode": "Filament end G-code",
    "filament_flush_temp": "Flush temperature",
    "filament_flush_temp_fast": "Flush temperature, fast mode",
    "filament_flush_volumetric_speed": "Flush volumetric speed",
    "filament_ironing_flow": "Ironing flow, for this filament",
    "filament_ironing_inset": "Ironing inset, for this filament",
    "filament_ironing_spacing": "Ironing line spacing, for this filament",
    "filament_ironing_speed": "Ironing speed, for this filament",
    "filament_pre_cooling_temperature":
        "Pre-cooling temperature, extruder change",
    "filament_pre_cooling_temperature_nc":
        "Pre-cooling temperature, hotend change",
    "filament_prime_volume": "Prime volume of the filament",
    "filament_prime_volume_nc": "Prime volume of the filament, hotend change",
    "filament_ramming_travel_time": "Ramming travel time, extruder change",
    "filament_ramming_travel_time_nc": "Ramming travel time, hotend change",
    "filament_ramming_volumetric_speed":
        "Ramming volumetric speed, extruder change",
    "filament_ramming_volumetric_speed_nc":
        "Ramming volumetric speed, hotend change",
    "filament_start_gcode": "Filament start G-code",
    "filament_type": "Filament type",
    "filament_vendor": "Filament vendor",
    "first_x_layer_fan_speed": "First layers fan speed",
    "flush_volumes_vector": "Flush volumes for loading and unloading",
    "full_fan_speed_layer": "Part cooling fan at full speed from layer",
    "hot_plate_temp_initial_layer":
        "First layer bed temperature on the smooth hot plate",
    "initial_layer_infill_speed": "First layer infill speed",
    "inner_wall_filament_id": "Filament for inner walls",
    "input_shaping_damp_x": "Input shaping damping, X axis",
    "input_shaping_damp_y": "Input shaping damping, Y axis",
    "input_shaping_freq_x": "Input shaping frequency, X axis",
    "input_shaping_freq_y": "Input shaping frequency, Y axis",
    "internal_bridge_speed": "Internal bridge speed",
    "internal_solid_filament_id": "Filament for internal solid infill",
    "lightning_prune_angle": "Lightning infill prune angle",
    "machine_end_gcode": "Printer end G-code",
    "machine_start_gcode": "Printer start G-code",
    "max_layer_height": "Maximum layer height",
    "max_resonance_avoidance_speed": "Resonance avoidance, highest speed",
    "min_layer_height": "Minimum layer height",
    "min_resonance_avoidance_speed": "Resonance avoidance, lowest speed",
    "nozzle_temperature_range_high": "Highest recommended nozzle temperature",
    "nozzle_temperature_range_low": "Lowest recommended nozzle temperature",
    "ooze_prevention": "Ooze prevention",
    "outer_wall_filament_id": "Filament for outer walls",
    "bottom_surface_filament_id": "Filament for the bottom surface",
    "overhang_1_4_speed": "Overhang speed, 10% to 25% overhang",
    "overhang_2_4_speed": "Overhang speed, 25% to 50% overhang",
    "overhang_3_4_speed": "Overhang speed, 50% to 75% overhang",
    "overhang_4_4_speed": "Overhang speed, 75% to 100% overhang",
    "prime_tower_enable_framework": "Prime tower internal ribs",
    "prime_tower_infill_gap": "Prime tower infill gap",
    "prime_tower_skip_points": "Prime tower skip points",
    "print_flow_ratio": "Flow ratio of all printed lines",
    "retract_lift_enforce": "Z-hop on surfaces",
    "seam_gap": "Seam gap",
    "sparse_infill_filament_id": "Filament for sparse infill",
    "supertack_plate_temp": "Bed temperature on the Cool Plate SuperTack",
    "supertack_plate_temp_initial_layer":
        "First layer bed temperature on the Cool Plate SuperTack",
    "slow_down_min_speed": "Lowest speed when slowing down for cooling",
    "support_angle": "Support pattern angle",
    "support_style": "Support style",
    "textured_cool_plate_temp": "Bed temperature on the textured cool plate",
    "textured_cool_plate_temp_initial_layer":
        "First layer bed temperature on the textured cool plate",
    "textured_plate_temp_initial_layer":
        "First layer bed temperature on the textured PEI plate",
    "travel_slope": "Travel angle of Z-hop",
    "tree_support_auto_brim": "Tree support automatic brim width",
    "tree_support_branch_angle_organic":
        "Tree support branch angle, organic trees",
    "time_cost": "Cost of an hour of printing",
    "top_surface_filament_id": "Filament for the top surface",
    "travel_speed_z": "Travel speed up and down",
    "wipe_tower_filament": "Filament for the prime tower",
    "wipe_tower_fillet_wall": "Prime tower rounded ribs",
    "wipe_tower_rib_width": "Prime tower rib width",
    "wipe_tower_wall_type": "Prime tower wall type",
    "wiping_volumes_extruders": "Purging volumes for each tool",
}

# Written in OrcaSlicer's source code, but not shown by it.
_HELPS = {
    f"overhang_{i}_4_speed":
        "Speed for wall lines that hang over by this share of the line "
        "width. 0 means that the wall speed is used."
    for i in range(1, 5)}

_UNITS = {
    "mm/s": "mm per second", "mm/s\u00b2": "mm per second squared",
    "mm/s or %": "mm per second or percent",
    "mm/s\u00b2 or %": "mm per second squared or percent",
    "mm\u00b2": "square mm", "mm\u00b3": "cubic mm",
    "mm\u00b3/s": "cubic mm per second",
    "mm\u00b3/s\u00b2": "cubic mm per second squared",
    "mm or %": "mm or percent", "%": "percent", "\u00b0": "degrees",
    "\u2103": "degrees C", "\u2206\u2103": "degrees C", "s": "seconds",
    "g": "grams", "g/cm\u00b3": "grams per cubic cm", "layer": "layers",
    "N": "newtons", "money/kg": "money per kg", "money/h": "money per hour",
}

_FILAMENTS_BY_KEY = {e[0]: e for e in FILAMENTS}
_FLUSH_BY_KEY = {e[0]: e for e in FLUSH_TOGGLES}


def _own_text(key):
    """Our (label, help, unit) for a setting, or None."""
    entry = (_CURATED_BY_KEY.get(key) or _FILAMENTS_BY_KEY.get(key)
             or _FLUSH_BY_KEY.get(key))
    if not entry:
        return None
    return entry[1], entry[2], entry[3] if len(entry) > 3 else None


def label_for(key):
    """Our plain-language label, else OrcaSlicer's name, else the key."""
    own = _own_text(key)
    if own:
        return own[0]
    if key in _NAMES:
        return _NAMES[key]
    texts = ORCA_TEXTS.get(key, {})
    if "overrides" in texts:
        return label_for(texts["overrides"]) + ", for this filament"
    name = texts.get("name")
    if not name:
        return key
    for ending, word in _NAME_ENDINGS:
        if key.endswith(ending) and word not in name.lower():
            return f"{name} {word}"
    return name


def help_for(key):
    """What the setting does, in our words or OrcaSlicer's, or ""."""
    own = _own_text(key)
    if own:
        return own[1]
    texts = ORCA_TEXTS.get(key, {})
    if "overrides" in texts:
        return ('Replaces the printer\'s setting for this filament. The '
                'value "nil" means that the printer\'s setting is used.\n\n'
                + help_for(texts["overrides"])).strip()
    return texts.get("help") or _HELPS.get(key, "")


def unit_for(key):
    """The unit in words, or ""."""
    own = _own_text(key)
    if own:
        return own[2] or ""
    texts = ORCA_TEXTS.get(key, {})
    if "overrides" in texts:
        return unit_for(texts["overrides"])
    unit = texts.get("unit", "")
    return _UNITS.get(unit, unit)


# ------------------------------------------------- which tab a setting is on

# Every curated tab also lists ALL its remaining settings (as links to
# their edit pages), so nothing is hidden behind the curated selection.
# They are on the tab and under the heading where OrcaSlicer has them:
# {tab: {group: [setting, ...]}}, read from OrcaSlicer's source code by
# scripts/read_orca_tabs.py.
ORCA_TABS = json.loads(
    Path(__file__).with_name("orca_tabs.json")
    .read_text(encoding="utf-8"))["tabs"]

# The one difference: these groups, spread over OrcaSlicer's Support and
# Others tabs, are together on our Adhesion tab.
_ADHESION_GROUPS = ("Brim", "Skirt", "Raft")

# setting -> (tab, OrcaSlicer's heading), in OrcaSlicer's order.
_ORCA_PLACES = {
    key: ("adhesion" if group in _ADHESION_GROUPS else tab.lower(), group)
    for tab, groups in ORCA_TABS.items()
    for group, keys in groups.items() for key in keys}
_ORCA_ORDER = {key: i for i, key in enumerate(_ORCA_PLACES)}

# A setting that OrcaSlicer stores and does not show in its window is
# assigned by its name. Order matters: speed words are checked before
# strength words so initial_layer_fan_speed lands on Speed, not Quality.

_TOPIC_RULES = [
    # These two are checked first: their topics use words the broader
    # quality/strength needles would otherwise claim.
    ("multimaterial", ("flush_", "prime_tower", "prime_volume",
                       "wipe_tower")),
    ("others", ("fuzzy", "spiral", "timelapse", "exclude_object",
                "gcode_add_line_number", "print_sequence", "print_order",
                "slicing_mode")),
    ("speed", ("_speed", "speed_", "_acceleration", "acceleration_",
               "_jerk", "jerk_", "slowdown", "slow_down")),
    ("support", ("support", "tree_", "raft_", "bridge_no_",
                 "max_bridge_length")),
    ("adhesion", ("brim", "skirt", "elefant_foot", "draft_shield")),
    ("strength", ("infill", "shell", "wall_loops", "top_surface",
                  "bottom_surface", "bridge", "anchor", "solid_")),
    ("quality", ("layer_height", "line_width", "seam", "ironing", "wall",
                 "precise", "resolution", "xy_", "gap_",
                 "detect_", "slice_", "precision", "overhang",
                 "hole_", "contour_", "corner_", "smooth", "polish",
                 "arc_fitting", "circle_", "top_", "bottom_", "only_one",
                 "initial_layer", "first_layer",
                 "z_direction", "compensation")),
]


# Settings that only Bambu Studio has and the needle rules would misfile,
# pinned to the tab its own GUI shows them on (verified against the real
# GUI, 2026-08-26). E.g. smooth_speed_discontinuity_area contains "_speed"
# but lives on Studio's Quality tab, not Speed.
_TOPIC_OVERRIDES = {
    "smooth_speed_discontinuity_area": "quality",
    "smooth_coefficient": "quality",
    "avoid_crossing_wall_includes_support": "quality",
}

# Keys Bambu Studio's GUI writes TOGETHER when a per-object infill
# density is set (verified in the 2026-08-27 specimen project): the
# skin and skeleton variants silently receive the same value.
OBJECT_COMPANION_KEYS = {
    "sparse_infill_density": ("skeleton_infill_density",
                              "skin_infill_density"),
}

# What OrcaSlicer reads from a single object; it takes everything else
# from the project, whatever the object says. Read from its source code by
# scripts/read_orca_object_settings.py. The two print_extruder keys say
# which nozzle each value of a list is for.
OBJECT_SETTINGS = frozenset(json.loads(
    Path(__file__).with_name("orca_object_settings.json")
    .read_text(encoding="utf-8"))["settings"]) - {
        "print_extruder_id", "print_extruder_variant"}

# The speeds on an object's page. The speeds of the first layer are not
# among OBJECT_SETTINGS: they are the project's for every object.
OBJECT_SPEED_KEYS = (
    "outer_wall_speed", "inner_wall_speed", "sparse_infill_speed",
    "internal_solid_infill_speed", "top_surface_speed",
)

# The shortlist offered up front on the per-object settings page -
# the settings Studio's own object panel surfaces most prominently.
# Only keys present in the open project are shown; every other one an
# object can have is reachable through the page's search.
OBJECT_CURATED_KEYS = (
    "sparse_infill_density", "sparse_infill_pattern", "wall_loops",
    "top_shell_layers", "bottom_shell_layers", "enable_support",
    "support_type", "support_threshold_angle", "seam_position",
    "ironing_type", "brim_type",
) + OBJECT_SPEED_KEYS

# Fields whose value is millimetres or a percentage ("mm or %" in the
# slicer GUI). A large bare number typed here triggers the same
# "Is it N% or N mm?" validation question Bambu Studio pops.
MM_OR_PERCENT_KEYS = {"max_travel_detour_distance"}


def tab_for(key):
    """Which curated tab a process-scope key belongs on, or None."""
    if key in _ORCA_PLACES:
        return _ORCA_PLACES[key][0]
    if key in _TOPIC_OVERRIDES:
        return _TOPIC_OVERRIDES[key]
    for tab_id, needles in _TOPIC_RULES:
        for needle in needles:
            if needle in key:
                return tab_id
    return None


def is_print_setting(key):
    """Whether OrcaSlicer has the key in its print settings window."""
    return key in _ORCA_PLACES


def by_group(keys):
    """[(OrcaSlicer's heading or None, [key, ...]), ...] in the order of
    OrcaSlicer's window; what it does not show there comes last."""
    groups = {}
    for key in sorted(keys, key=lambda k: (_ORCA_ORDER.get(k, 9999), k)):
        _tab, group = _ORCA_PLACES.get(key, (None, None))
        groups.setdefault(group, []).append(key)
    return list(groups.items())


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
