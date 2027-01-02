"""JSON Schemas for choicegraph's YAML files, and the checks of a file that check and the loaders run with them.

Fourteen kinds of file have a schema: ``project.yaml``, ``local.yaml``, ``package.yaml``, ``entities.yaml``,
``summaries.yaml``, ``constants.yaml``, ``segments.yaml``, a scenario (``scenarios/*.yaml``), a study (``studies/*.yaml``),
a model spec (any YAML a step names with ``model:`` or ``spec:``), an extension's
``models.yaml``, a ``calibration.yaml``, an ``estimation.yaml`` and the ``<spec>.parameters.yaml`` beside a spec. Editors
that read JSON Schema check and complete these files as you type; ``choicegraph schema PROJECT`` writes the schemas and
points VS Code at them.

The schemas name every key the loaders read, so a key they don't know (a typo such as
``nestz:``) is a problem with its file and line (:func:`check`). A value of the wrong
type stops the load of its file too (:func:`expect`). Values that need more than a
shape (expressions, alternatives, file names) are still checked by the loaders.

Both run a small checker that knows the parts of JSON Schema used here
(type, properties, additionalProperties, required, enum, items, anyOf, if/then/else,
minimum, minItems, maxItems, $ref to $defs), so choicegraph needs no schema library.
"""

from __future__ import annotations

import functools
import json
from pathlib import Path
from typing import NamedTuple

from ._closest_name import near
from ._yaml import SOLVE_KEYS, STEP_KEYS, parsed, split_step
from .benefit_units import CURRENCY, UNITS
from .errors import SpecError
from .shadow_prices import BALANCES
from .spec import LEG_KEYS, SAMPLE_METHODS, SEQUENCE_KEYS
from .spec_expressions import ALT_LEGS
from .yaml_lines import hold, located

NO_FORM = "is not one of the forms this key takes"
DRAFT = "http://json-schema.org/draft-07/schema#"
KINDS = (
    "project",
    "local",
    "package",
    "entities",
    "model",
    "extension_models",
    "summaries",
    "constants",
    "segments",
    "scenario",
    "study",
    "calibration",
    "estimation",
    "parameters",
    "validation",
)

# ---------------------------------------------------------------- building blocks
STR = {"type": "string"}
NUM = {"type": "number"}
INT = {"type": "integer"}
YEAR = {"type": ["string", "integer"]}  # text that may be a year: 2050 is a number to YAML
BOOL = {"type": "boolean"}
NAMES = {"anyOf": [STR, {"type": "array", "items": STR}], "description": "a name, or a list of names"}
EXPR = {"type": ["string", "number", "boolean"], "description": "an expression"}
EXPRS = {"type": "object", "additionalProperties": EXPR}
ANY_MAP = {"type": "object"}
AS = {
    "type": ["string", "object"],
    "additionalProperties": {"type": ["string", "integer"]},
    "minProperties": 1,
    "maxProperties": 1,
    "description": "the column the choice is written to, or {column: alternative} for a yes/no flag",
    "title": "Column for the choice",
}
BLOCKS = {
    "type": "integer",
    "minimum": 1,
    "description": "how many blocks of households the step runs in, in a run in blocks (1: every household together)",
    "title": "Blocks of its own",
}
CHUNK_MB = {
    "type": ["number", "null"],
    "exclusiveMinimum": 0,
    "description": "memory budget in MB (512 by default), or null for none",
    "title": "Memory for one chunk",
}


def obj(props: dict, required: tuple = (), description: str = "") -> dict:
    """A mapping that takes exactly these keys."""
    out: dict = {"type": "object", "properties": props, "additionalProperties": False}
    if required:
        out["required"] = list(required)
    if description:
        out["description"] = description
    return out


def described(schema: dict, text: str, title: str = "") -> dict:
    """title: the plain name of the key, which an editor shows above the text and choicegraph ui in place of the key."""
    return {**schema, "description": text, **({"title": title} if title else {})}


def or_null(schema: dict) -> dict:
    """The schema of a value that may also be null, which takes out what a project that this one extends gives."""
    types = schema["type"]
    return {**schema, "type": [*([types] if isinstance(types, str) else types), "null"]}


REASONS = {
    "anyOf": [
        {"enum": ["all", "none", True, False]},
        {
            "type": "string",
            "pattern": r"^\s*\d+(\.\d+)?\s*%\s*$",
            "description": "all, none, or a percent such as 1%",
        },
        {"type": "object", "additionalProperties": {"type": ["integer", "array"], "items": INT}},
    ],
    "description": "whose reasons the choice log keeps: none (the default), all, a percent such as 1%, or {households: [ids]}",
    "title": "Whose reasons",
}

# ---------------------------------------------------------------- project.yaml
_CHANGED = {
    "type": ["string", "object"],
    "properties": {"file": described(STR, "a CSV of changed rows (name, index, value), beside the values here")},
    "additionalProperties": described(
        NUM,
        "the new value of name, or of name[key/alternative]: * is any text and a|b either, for numbers that the model's "
        "CSV has",
    ),
    "minProperties": 1,
}
_SKIM_KEYS = {
    "store": described(STR, "the skim store folder", "Skim store"),
    "omx": {
        **NAMES,
        "description": "the OMX file that the store is made from, or a list of them that are read as one",
        "title": "Skim files",
    },
    "small_zones": described(STR, "two zone levels: the folder of small zones and their pair skims", "Small zones"),
    "times": {
        "title": "Skims times a number",
        "type": "object",
        "additionalProperties": {"type": "number", "minimum": 0},
        "description": 'skims to read times a number, by name without the period: * any text, a|b either ({"*_FAR": 1.2})',
    },
}
_SKIM_ENTRY = {"anyOf": [described(STR, "the skim store folder"), obj(_SKIM_KEYS, ("store",))]}
_SKIM_LIST = {
    "type": "array",
    "items": {"anyOf": [*_SKIM_ENTRY["anyOf"], obj({"times": _SKIM_KEYS["times"]}, ("times",))]},
    "minItems": 1,
}
_DRAW = obj(
    {
        "normal": described(STR, "standard normal draws, from keyed uniform draws of this name"),
        "uniform": described(STR, "uniform draws between 0 and 1 of this name"),
    },
)
_LOOP = {
    "type": "object",
    "required": ["loop"],
    "additionalProperties": False,
    "properties": {
        "loop": {
            "type": "object",
            "required": ["name", "max_iterations", "steps"],
            "additionalProperties": False,
            "properties": {
                "name": STR,
                "max_iterations": {"type": "integer", "minimum": 1},
                "until": described(
                    {"type": "object", "properties": {"demand_change": {"type": "number", "exclusiveMinimum": 0}}},
                    "when to stop: the car trips moved less than demand_change (0.01 is 1%)",
                ),
                "average": ANY_MAP,
                "keep_versions": {"anyOf": [{"type": "integer", "minimum": 1}, {"enum": ["all"]}]},
                "description": STR,
                "steps": described({"type": "array", "items": STR}, "the packages and stages it repeats, in order"),
            },
        }
    },
}

_RUN_FLOW = {"type": "array", "items": {"anyOf": [STR, _LOOP]}}

_COLUMNS = or_null({"type": "object", "additionalProperties": or_null(STR)})
_INPUT = {
    **obj(
        {
            "file": described(
                or_null(STR), "the table's file in the inputs folder; without .parquet or .csv, whichever there is"
            ),
            "rename": described(_COLUMNS, "{name in the file: name in the table}"),
            "comment": described(or_null(STR), "a CSV's comment prefix, such as #"),
            "number_rows": described(or_null(BOOL), "a file with no key column gets its row numbers from 0"),
            "links": described(_COLUMNS, "{link: the column holding its target's key}"),
            "python": described(
                or_null(STR), "file.py:function, called as function(world, table, **args) for the table to use"
            ),
            "args": described(or_null(ANY_MAP), "keyword arguments for the function; {option} is filled in"),
        }
    ),
    "type": ["string", "object", "null"],
    "description": "the table's file, or a mapping of file:, rename:, links:, python: and the rest; over a project that this "
    "one extends, only the keys that change, and null takes one out",
}
_FETCH = obj(
    {
        "files": described(
            {"type": "array", "items": STR, "minItems": 1}, "the files, as inputs: and skims: name them"
        ),
        "command": described(
            STR,
            "the command that brings them; {inputs} is the inputs folder, {here} the folder of this project.yaml, "
            "{python} the Python that choicegraph runs on",
        ),
        "from": described(
            {"type": "string", "pattern": "^https?://"},
            "in place of command: the address of a .tar.gz or .zip that holds them, or of the one file; choicegraph fetch "
            "downloads it",
        ),
        "sha256": described(
            {"type": "string", "pattern": "^[0-9a-fA-F]{64}$"},
            "the SHA-256 checksum of the file at from:; any other file is refused",
        ),
        "to": described(
            STR,
            "the folder that what is at from: goes to, with {inputs} or {here} (default: {inputs}, the inputs folder)",
        ),
    },
    ("files",),
)
_STEP_CHANGE = {
    "type": ["object", "null"],
    "properties": {
        **dict.fromkeys(
            ("python", "model", "spec", "kind", "link", "then", "description"), {"type": ["string", "null"]}
        ),
        **dict.fromkeys(("reads", "writes", "skims"), {**NAMES, "anyOf": [*NAMES["anyOf"], {"type": "null"}]}),
    },
}
PROJECT = obj(
    {
        "name": described(STR, "what the app and the results call the project", "Name"),
        "description": described(
            YEAR, "what the project is, in a few words, such as today or 2050, beside its scenarios", "Description"
        ),
        "extends": described(
            STR,
            "one parent project, which this one holds the changes to: <extension>/<starter> (activitysim/mtc) or a "
            "path to a project folder; options:, inputs:, fetch:, map:, steps: and coefficients: hold only what changes, "
            "every other key replaces the parent's",
            "Starts from",
        ),
        "keep_aside": {
            "type": ["string", "number", "null"],
            "title": "Homes kept aside",
            "description": "of a survey: the share of its households, such as 1/3, that estimate and calibrate don't see, "
            "and that validate reads alone",
        },
        "ai_chat": described(
            obj(
                {
                    "share_simulated": described(
                        BOOL,
                        "true lets the AI read the household that is open in Explain: its people, trips and choices. Only for "
                        "households that a model made up, never for people who answered a survey",
                        "Share simulated households",
                    ),
                    "share_surveys": described(
                        {"type": "array", "items": STR},
                        "the surveys, each by the name of its folder, of which the AI may see records: at most 50 for a question, with no "
                        "id and no zone. They go to the company behind the AI, which the survey's agreement may forbid",
                        "Share records of surveys",
                    ),
                }
            ),
            "what an AI chat (choicegraph mcp) may be told beyond totals; a project that extends this one does not get it",
            "AI chat",
        ),
        "seed": described(
            INT,
            "where the random draws start: the same seed makes the same choices again, another one shows how much of a result is random variation",
            "Random seed",
        ),
        "data": described(
            {"type": ["string", "null"]},
            "a function that loads more of the run's data: file.py:function (null drops that of the project it extends)",
            "A function that loads data",
        ),
        "inputs": described(
            {"type": "object", "additionalProperties": _INPUT},
            "which file fills which table, in the order they load",
            "Files of the tables",
        ),
        "fetch": described(
            {"type": "object", "additionalProperties": {"anyOf": [_FETCH, {"type": "null"}]}},
            "what brings the data files, by what each brings (the example's data): a command, shown when a file is not there and "
            "never run by itself, or an address that choicegraph fetch downloads (null takes out one of the project it extends)",
            "Commands that bring the files",
        ),
        "map": described(
            or_null(
                obj(
                    {
                        "zones": described(
                            or_null(STR),
                            "the file with one shape for each zone, from the project folder: GeoJSON (.geojson), a shapefile (.shp), "
                            "GeoPackage (.gpkg) or GeoParquet (.parquet)",
                            "File of the shapes",
                        ),
                        "id": described(
                            or_null(STR),
                            "the property that holds the zone's number; left out: the one named as the key of the zones "
                            "table, or the feature's own id",
                            "Number of a zone",
                        ),
                        "credit": described(
                            or_null(STR), "whose shapes they are, shown in the corner of the map", "Credit on the map"
                        ),
                        "layer": described(
                            or_null(STR),
                            "the layer of a GeoPackage that has the zones, when it has several",
                            "Layer of the file",
                        ),
                        "of": described(
                            or_null(STR),
                            "when the shapes are of larger zones: the column of the zones table that says in which of them each "
                            "zone is, such as TAZ. The maps then draw and colour the larger ones, and say so",
                            "The shapes are of",
                        ),
                        "nodes": described(
                            or_null(STR),
                            "the file with a point for each node of the road and transit network, for the map of its volumes: "
                            "a CSV or Parquet table with node, and lon and lat, or x and y as the zones' file has them",
                            "Points of the network",
                        ),
                    }
                )
            ),
            "the shapes of the zones and the points of the network, which the maps of choicegraph ui draw; no run reads them",
            "Shapes of the zones and the network",
        ),
        "sample": described(
            {"type": ["string", "integer", "array", "null"]},
            "the households a run uses: all (the default), a number or a share of them at random (1000, 10%), a list "
            "of ids, or a file of ids in the inputs folder",
            "Households",
        ),
        "options": described(ANY_MAP, "values the project's own code reads, and {name} in inputs:", "Options"),
        "steps": described(
            {"type": "object", "additionalProperties": _STEP_CHANGE},
            "changes to single steps of the packages, by the step's name (<package>.<step> where two packages have it): merged into the step key by key "
            "(null deletes a key), null takes the step out, after:, before: or first_in: moves it, and a name that "
            "is no step adds one (use:, python: or model:, and a place), so a project changes its steps without "
            "copying package.yaml",
            "Changes to steps",
        ),
        "coefficients": described(
            {"type": "object", "additionalProperties": or_null(_CHANGED)},
            "coefficients the project changes, by model: a few values, {coef_ivt[work]: -0.02}, or a CSV (name, index, "
            "value) in the project folder with only the changed rows; they go over those of the projects it extends, and "
            "null drops those",
            "Changed coefficients",
        ),
        "run": described(
            {
                "anyOf": [
                    _RUN_FLOW,
                    {
                        "type": "object",
                        "minProperties": 1,
                        "additionalProperties": _RUN_FLOW,
                    },
                ]
            },
            "what a run runs, in order: a package, package.stage, or a loop over several of them; "
            "or named flows, run: {name: [...]}, the first one the default. The packages it names are the project's",
            "Run order",
        ),
        "skip_failed_households": described(
            {"type": ["string", "integer"]},
            "go on without households whose choosers have no available alternative: none (stop, the default), "
            "a number of households, or a share of them such as 0.01%",
            "A chooser with no available alternative",
        ),
        "method": described(
            {"enum": ["monte_carlo", "eet"]},
            "how micro choices are drawn: eet, explicit error terms (the default), or monte_carlo, one draw against the probabilities",
            "How a choice is made",
        ),
        "skims": {
            "anyOf": [*_SKIM_ENTRY["anyOf"], _SKIM_LIST],
            "description": "the run's skims, in the inputs folder: an OMX file, a store folder, or store: and omx: (and small_zones:, times:); "
            "a list lays each over the ones before it",
            "title": "Skims",
        },
        "save": described(
            obj(
                {
                    "reasons": REASONS,
                    "state": described(
                        BOOL,
                        "false leaves out the tables and the choices, which explain and resume read (default true)",
                        "Tables and choices",
                    ),
                    "margin": described(
                        BOOL,
                        "true keeps how far ahead of the runner-up each choice came, a column of the choice log, with "
                        "method: eet (default false)",
                        "How close each choice was",
                    ),
                    "checkpoints": {
                        "anyOf": [
                            {"enum": ["all", "stages", "none", "auto"]},
                            {"type": "array", "items": STR},
                            obj(
                                {
                                    "steps": {
                                        "anyOf": [
                                            {"enum": ["all", "stages", "none", "auto"]},
                                            {"type": "array", "items": STR},
                                        ]
                                    },
                                    "keep": {"enum": ["all", "latest"]},
                                }
                            ),
                        ],
                        "description": "checkpoints a run writes as it goes, to carry on from: all, stages (after each "
                        "stage), none or the steps; keep: latest leaves the newest. Default auto: stages for a run that "
                        "scenarios start from, else none",
                        "title": "Checkpoints",
                    },
                    "passes": {
                        "anyOf": [
                            {"enum": ["all", "none"]},
                            {"type": "array", "items": {"type": "integer", "minimum": 1}},
                            obj({"last": {"type": "integer", "minimum": 1}}),
                        ],
                        "description": "passes of a loop a run keeps whole, to debug it: none (the default), all, a list "
                        "such as [1, 2], or {last: 3}",
                        "title": "Passes of a loop",
                    },
                }
            ),
            "what a run keeps on disk beside its results",
            "Saved outputs",
        ),
    }
)

# ---------------------------------------------------------------- package.yaml and entities.yaml
_VALUE = {"type": ["integer", "string"]}
OUT = "null takes out what a file below says"  # of entities.yaml: the starter's or the extension's
COLUMN = obj(
    {
        "type": described(
            {"enum": ["int", "float", "bool", "str", None]},
            "what the column holds; a run checks the inputs against it",
            "What it holds",
        ),
        "min": described({"type": ["number", "null"]}, "the smallest value allowed", "Smallest"),
        "max": described({"type": ["number", "null"]}, "the largest value allowed", "Largest"),
        "codes": {
            "anyOf": [
                {"type": "array", "items": _VALUE, "minItems": 1},
                {"type": "object", "additionalProperties": {"type": ["string", "null"]}, "minProperties": 1},
                {"type": "null"},
            ],
            "description": "every value the column may hold: a list, or each value and what it means",
            "title": "Codes",
        },
        "missing": described(
            {"enum": ["ok", None]}, "rows may have no value (without this, that is an error)", "May be empty"
        ),
        "unit": described({"type": ["string", "null"]}, "what it is counted in, for those who read it", "Unit"),
        "description": described({"type": ["string", "null"]}, "what it is, in plain words", "Meaning"),
        "draw": {
            "anyOf": [_DRAW, {"type": "null"}],
            "description": "a random draw per row, {normal: name} or {uniform: name}, when the input has none",
            "title": "Drawn at random",
        },
    },
    description=f"what a column holds; without type or codes it is not checked. In a project over a starter, {OUT}",
)
ATTRS = {
    "anyOf": [
        STR,
        {"type": "array", "items": STR},
        {
            "type": "object",
            "additionalProperties": {"anyOf": [COLUMN, {"enum": ["int", "float", "bool", "str", None]}]},
        },
    ],
    "description": "the stored columns: a list of names, or each name and what it holds",
}
CHECK = obj(
    {
        "that": described(EXPR, "a formula that is true for a good row", "Every row"),
        "level": described(
            {"enum": ["error", "warn", "none"]},
            "error (the default) stops the run; warn only reports; none ends a check of a file below",
            "When a row does not",
        ),
        "says": described(STR, "the rule in words, for the report", "In words"),
    },
    ("that",),
)

NOT_IMPORTED = {
    "type": "array",
    "items": STR,
    "description": "rows the ActivitySim importer could not convert (import_report.md); check fails until you write them and delete this key",
}

ENTITY = obj(
    {
        "key": described(STR, "the key column"),
        "attrs": ATTRS,
        "checks": described({"type": "array", "items": CHECK}, "formulas that every loaded row should meet"),
        "derived": {
            "type": "object",
            "additionalProperties": {**EXPR, "type": [*EXPR["type"], "null"]},
            "description": f"columns worked out by a formula; {OUT}",
        },
        "not_imported": NOT_IMPORTED,
        "weight": described(BOOL, "rows carry a weight column (fractional mode)"),
        "as": STR,
        "links": {
            "type": "object",
            "additionalProperties": obj(
                {
                    "to": described(STR, "the entity the link points to", "Points to"),
                    "many": described(BOOL, "each row points to several rows, and not to one", "To many rows"),
                    "back": described(
                        {"type": ["string", "null"]}, "the name of the rows that point here", "Seen from there"
                    ),
                    "missing": described(
                        {"enum": ["ok", None]},
                        "rows of the inputs may leave the link empty (without this, that is an error)",
                        "May be empty",
                    ),
                },
                ("to",),
            ),
        },
    },
    ("key",),
)
ENTITIES = {"type": "object", "additionalProperties": ENTITY}

STAGE = described(
    {"type": "string", "pattern": "^[a-z][a-z0-9_]*$"},
    "starts a stage of this name (lowercase letters, digits and underscores), which runs until the next stage:; "
    "project.yaml's run: arranges stages and loops",
)
_STEP_COMMON = {
    "stage": STAGE,
    "description": STR,
    "with": described(ANY_MAP, "the kind's options"),
    "reads": NAMES,
    "writes": NAMES,
}
MODEL_STEP = obj(
    {
        "model": described(STR, "the spec file"),
        "kind": STR,
        "chunk_mb": CHUNK_MB,
        "blocks": BLOCKS,
        "as": AS,
        "link": STR,
        "then": STR,
        **_STEP_COMMON,
    },
    ("model",),
)
PYTHON_STEP = obj(
    {
        "python": described(STR, "module.function in the package folder"),
        "skims": NAMES,
        "blocks": BLOCKS,
        **_STEP_COMMON,
    },
    ("python",),
)
USE_STEP = obj(
    {
        "use": described(STR, "<extension>.<model>"),
        "spec": described(STR, "the project's spec file; without it, models/<model>.yaml of the package"),
        "stage": STAGE,
        "description": STR,
        "with": ANY_MAP,
        "chunk_mb": CHUNK_MB,
        "blocks": BLOCKS,
    },
    ("use",),
)
USE_NAME = described(STR, "<extension>.<model>, the bare form of a use: step with models/<model>.yaml")
OD_STEP = obj(
    {
        "od_matrices": obj(
            {
                "name": STR,
                "from": STR,
                "mode": STR,
                "mode_column": STR,
                "weight": STR,
                "expand": {"type": "boolean"},
                "origin": STR,
                "destination": STR,
                "period": {"anyOf": [STR, obj({"outbound": STR, "return": STR}, ("outbound", "return"))]},
                "classes": {"type": ["string", "object"]},
                "by": described(
                    {"type": "object", "additionalProperties": STR},
                    "who makes the trips, for a step that says who uses each road or line: a name and a column, or a link path",
                ),
                "description": STR,
            },
            ("from", "origin", "destination", "classes"),
        ),
        "stage": STAGE,
        "description": STR,
    },
    ("od_matrices",),
)
STEP_NAME = described(
    {"type": "string", "pattern": "^[A-Za-z_][A-Za-z0-9_]*$"},
    "a step by its name: models/<name>.yaml holds its settings and its spec",
)
STEP = {"anyOf": [STEP_NAME, MODEL_STEP, PYTHON_STEP, USE_STEP, USE_NAME, OD_STEP]}

# the settings of a step package.yaml lists by name, as top-level keys of models/<name>.yaml (_yaml.STEP_KEYS)
_OD = OD_STEP["properties"]["od_matrices"]
STEP_SETTINGS = {
    "use": described(STR, "the extension's model or step this is, where its name is another: <extension>.<name>"),
    "python": PYTHON_STEP["properties"]["python"],
    "od_matrices": described(
        {**_OD, "required": ["from", "origin", "destination"]},
        "trips summed into matrices; the classes are the file's own classes: unless it names others",
    ),
    "kind": described(STR, "the kind of model that runs the spec: <extension>.<kind>", "Kind of model"),
    "as": AS,
    "link": described(STR, "the link the choice is stored as", "Link for the choice"),
    "then": described(STR, "module.function, called with the model's result", "Your code after it"),
    "reads": described(NAMES, "the tables and columns that the step's own code reads", "Reads"),
    "writes": described(NAMES, "the tables and columns that the step's own code writes", "Writes"),
    "skims": described(NAMES, "the skims that the step's own code reads", "Skims it reads"),
    "chunk_mb": CHUNK_MB,
    "blocks": BLOCKS,
    "description": described(STR, "what the step is for, which the graph shows", "What this step does"),
    "spec": described(STR, "another model's spec file, beside this one, that this step runs", "Runs the model of"),
    "with": described(ANY_MAP, "the options of the step or of its kind"),
    "like": described(STR, "a step whose with: this one starts from", "Starts from"),
}
STEP_FILE = obj(
    {**STEP_SETTINGS, "classes": described(ANY_MAP, "an od_matrices step's classes")},
    (),
    "a step with no spec of its own: its settings alone",
)
PACKAGE = obj(
    {
        "package": STR,
        "description": STR,
        "reads": described(NAMES, "measures this package reads from others"),
        "publishes": {"type": "object", "additionalProperties": obj({"key": STR, "by": NAMES}, ("key",))},
        "entities": ENTITIES,
        "steps": {
            "anyOf": [
                described(
                    {"type": "object", "additionalProperties": {"type": "array", "items": STEP, "minItems": 1}},
                    "each stage with the list of its steps, in the order they run",
                ),
                described({"type": "array", "items": STEP}, "the steps in order; stage: in a step starts a stage"),
            ]
        },
    }
)
ENTITIES_FILE = obj({"entities": ENTITIES})

# ---------------------------------------------------------------- model specs
_MODEL_NAME = described(STR, "the model's name, where it is not the file's")
_COEFFICIENTS = described(STR, "the coefficients CSV, where it is not the one with the file's name")
_UTILITY = {
    "type": "array",
    "items": {"type": ["string", "number"], "description": "one term"},
    "minItems": 1,
    "description": "a list with one term per item",
}
_BALANCE = described(
    {"enum": list(BALANCES), "default": "match"},
    "match: each gets its share of the supply; ceiling: none gets more than its supply",
    "What the supply is",
)
_SUPPLY = described(
    STR, "a formula of how many there is room for in each alternative, such as dest.jobs", "Room in each"
)
_SEGMENT = described(STR, "a column of the choosers: each of its values has prices of its own", "Separate prices by")
_DEMAND = described(STR, "a formula of how much room one chooser takes; 1 without it", "Room that one takes")
LEGS = {
    "orig": ("the zone that skims start from", "From"),
    "dest": ("the zone that skims go to", "To"),
    "period": ("the time of day of the skims", "Time of day"),
    "back_period": ("the time of day of the way back", "Time of day, on the way back"),
    "primary": ("the main destination of the tour, for a stop on the way", "The main destination"),
    "via": ("the zone in between, such as a park and ride lot", "The stop on the way"),
}
ROUNDS: dict[str, tuple[dict, str, str]] = {  # of sequence:, a key -> what it takes, what it does, and its name
    "rounds": (STR, "a column of the choosers with 1, 2, 3 and so on: the first ones choose first", "Rounds by"),
    "timetable": (STR, "whose time windows each choice fills, so that the next one fits around it", "Time windows of"),
    "previous_by": (
        STR,
        "whose earlier choice a chooser knows, where it is not whose windows they are",
        "The one before is of the same",
    ),
    "carry": (
        NAMES,
        "columns of the alternative chosen before, which formulas read as <name>_previous",
        "Known of the one before",
    ),
    "keep": (NAMES, "columns of the chosen alternative that the choosers get", "Kept of the choice"),
    "inside": (NAMES, "two columns, a start and an end: only alternatives between them are available", "Only between"),
}
CHOICE_SPEC = obj(
    {
        "model": _MODEL_NAME,
        "unit": described(STR, "the table of choosers", "Who chooses"),
        "type": described(
            {"enum": ["mnl", "nested_logit"]},
            "mnl: alternatives compete alike; nested_logit: alternatives of one nest compete more with each other",
            "Type of model",
        ),
        "alternatives": described(
            {"type": "array", "items": {"type": ["string", "integer"]}},
            "their names; left out where alternatives_from: names a table, whose rows they are",
        ),
        "allow_zero_probs": described(
            {"type": "boolean"},
            "choosers with no available alternative make no choice (no link is set) instead of stopping the run",
            "When nothing is available",
        ),
        "alternatives_from": {
            "anyOf": [
                described(STR, "the table the alternatives are rows of"),
                obj({"grid": ANY_MAP, "columns": ANY_MAP}),
            ]
        },
        "files": {
            "type": "object",
            "additionalProperties": STR,
            "description": "tables this model reads from files beside the spec: {tdd_alts: tdd_alternatives.csv}",
        },
        "sets": {"type": "object", "additionalProperties": {"type": "array"}},
        "keys": {
            "type": "object",
            "additionalProperties": {
                "anyOf": [STR, obj({"from": STR, "values": {"type": "array"}}, ("from", "values"))]
            },
            "description": "names for the data that indexes coefficients: purpose: chooser.tour_purpose",
        },
        "skim_sets": {
            "type": "object",
            "additionalProperties": {"anyOf": [STR, obj(dict.fromkeys(ALT_LEGS, STR))]},
            "description": "the skim prefix od[alt], do[alt], od_back[alt] and do_out[alt] read, by alternative or for x in set",
        },
        "utilities": {
            **_UTILITY,
            "description": "one list of terms for every alternative; p.name[alt] is a CSV column per alternative",
        },
        "availability": {
            "anyOf": [STR, EXPRS],
            "description": "when an alternative may be chosen: one condition for all of them, or one for each, by its "
            "name or for x in set",
        },
        "attributes": {
            "type": "object",
            "additionalProperties": {"anyOf": [EXPR, EXPRS]},
            "description": "data names: for every alternative, or under an alternative or for x in set",
        },
        "coefficients": _COEFFICIENTS,
        "filter": EXPR,
        "not_imported": NOT_IMPORTED,
        "nests": {
            "type": "object",
            "additionalProperties": {
                "anyOf": [STR, {"type": "array", "items": {"type": ["string", "integer"]}}],
                "description": "a list of members, or a set's name",
            },
            "description": "each nest's members (alternatives, nests, or a set's name); its scale is p.mu[<nest>]",
        },
        "od": described(
            obj({k: described({"type": ["string", "number"]}, *LEGS[k]) for k in LEG_KEYS}),
            "the zones and periods the skims are read for: orig, dest, period and, for the way back, back_period",
        ),
        "logsum_inputs": described(
            {"type": "object", "additionalProperties": {"type": ["object", "null"]}},
            "what the model of a logsum reads for each alternative, {model: {column: alt.x}}",
            "What the logsums' models read",
        ),
        "logsums": described(
            {"type": "object", "additionalProperties": STR},
            "the models whose logsums the formulas read as logsum.<name>, {name: its spec}",
            "Logsums of other models",
        ),
        "logsum_via": described(
            STR,
            "the spec that draws od.via (a park and ride lot) for each destination where another model reads this one's logsum",
            "Lots for its logsum",
        ),
        "benefits": described(
            obj(
                {
                    "money": described(
                        EXPR, "how much utility one dollar is to a chooser, above 0", "Worth of a dollar"
                    ),
                    "minutes": described(
                        EXPR, "how much utility one minute is to a chooser, above 0", "Worth of a minute"
                    ),
                    "check": described(
                        obj({k: {"type": "object", "additionalProperties": NUM} for k in UNITS}),
                        "skims that check raises a little to see that money and minutes are right, and how much one of each is: "
                        "{money: {TOLL: 0.01}} for a toll in cents",
                        "Skims to check them with",
                    ),
                    "value_of_time": described(
                        {**NUM, "exclusiveMinimum": 0},
                        "money an hour, the same for everybody, that turns minutes into money in a model without costs",
                        "Published value of time",
                    ),
                    "source": described(
                        STR, "where value_of_time is published; the results say so", "Where it is from"
                    ),
                    "income": described(
                        STR,
                        "the column with a household's income in a year, such as households.income",
                        "Yearly income",
                    ),
                    "currency": described({**STR, "default": CURRENCY}, "the sign of the money", "Currency"),
                    "prices": described(STR, "of when the money is, such as year-2000 dollars", "Prices of"),
                }
            ),
            "what a dollar and a minute are worth to a chooser, which gives who gains from a scenario in money",
            "Worth of money and time",
        ),
        "sequence": described(
            obj({k: described(*ROUNDS[k]) for k in SEQUENCE_KEYS}, ("rounds",)),
            "the choices of one chooser after another, each knowing those before it",
        ),
        "sample": obj(
            {
                "size": described(
                    INT, "how many alternatives each chooser draws", "Alternatives sampled for each chooser"
                ),
                "leave_out": described(
                    NAMES,
                    "coefficients whose terms the draw leaves out besides those of a logsum; calib_* takes several",
                    "Terms the draw leaves out",
                ),
                "spec": described(
                    STR,
                    "a spec of its own that draws the sample, in place of the model's own utility",
                    "A model of its own for the draw",
                ),
                "cap_at_available": described(
                    {**BOOL, "default": False},
                    "a chooser with fewer alternatives available than that draws only as many times",
                    "Fewer draws where fewer are available",
                ),
                "correction": described(
                    {**BOOL, "default": True},
                    "the choice allows for what the draw liked already; without it that counts twice",
                    "Correct for the draw",
                ),
                "method": described(
                    {"enum": list(SAMPLE_METHODS)},
                    "replacement: one draw after another, as ActivitySim; poisson: each alternative in or out by itself, "
                    "so that scenarios differ only where they should",
                    "How the draw is made",
                ),
            },
            ("size",),
        ),
        "shadow_pricing": obj({"supply": _SUPPLY, "segment": _SEGMENT, "balance": _BALANCE}, ("supply",)),
        "prepare": obj({"derived": EXPRS, "python": NAMES, "adds": NAMES}),
        "probabilities": obj(
            {"table": STR, "match": NAMES, "between": {"type": "object", "additionalProperties": {"type": "array"}}},
            ("table", "match"),
        ),
        "labels": described(
            {"type": "object", "additionalProperties": NAMES},
            "what explain calls the terms, {label: the names it takes}: coefficients, attributes, columns, constants, or a skim by the end of its name",
        ),
        "reasons": REASONS,
    },
    ("unit",),
    "a choice model: alternatives and their utilities, or a probabilities table",
)
ENTITY_SPEC = obj(
    {
        "model": _MODEL_NAME,
        "chooser": described(STR, "the choosing entity, optionally with a filter"),
        "alternatives": STR,
        "utility": _UTILITY,
        "available": EXPR,
        "shadow_pricing": obj(
            {"supply": _SUPPLY, "demand": _DEMAND, "balance": _BALANCE},
            ("supply",),
        ),
        "coefficients": _COEFFICIENTS,
        "description": STR,
        "reasons": REASONS,
    },
    ("chooser", "alternatives", "utility"),
    "a choice among another entity's rows (chooser: and utility:)",
)
_PLAIN_MODEL = {
    "if": {"type": "object", "required": ["chooser"]},
    "then": ENTITY_SPEC,
    "else": CHOICE_SPEC,
}


_FOUND = {  # how shadow prices are found: a key -> what it does, and its name
    "max_iterations": ("the most iterations; it stops sooner once every target is met", "Iterations at most"),
    "damping": ("how far each iteration moves the prices, above 0 and at most 1", "Size of a move"),
    "tolerance": ("the largest gap allowed, as a share of the target: 0.005 is half a percent", "Tolerance"),
    "max_iterations_saved": (
        "the most iterations of a run that starts from saved prices; as many as without them when it is empty",
        "Iterations at most, from saved prices",
    ),
    "size_threshold": (
        "targets of this size or less are left out when the targets are checked",
        "Ignore targets up to",
    ),
    "target_threshold": ("zones with a smaller target are not checked", "Smallest target checked"),
    "percent_tolerance": ("how far a zone may be off its target, in percent", "Tolerance"),
    "fail_threshold": (
        "it stops once this share of the zones or fewer are off, in percent",
        "Zones that may be outside it",
    ),
    "daysim_absolute_tolerance": ("how far a zone may be off its target, in people", "Tolerance, in people"),
    "daysim_percent_tolerance": ("how far a zone may be off its target, in percent", "Tolerance"),
}
_SOLVE = {
    "method": described(
        STR, "how the prices are found: expected, or a method of the step's kind", "Shadow pricing method"
    ),
    **{k: described({"type": ["number", "null"], "minimum": 0}, *_FOUND[k]) for k in SOLVE_KEYS if k in _FOUND},
    "scale_targets": described(
        {**BOOL, "default": True}, "the targets are scaled to add up to those who choose", "Scale the targets"
    ),
}


def _with_step(body: dict) -> dict:
    """A spec's schema that also takes the settings of the step the file is named after, and in shadow_pricing:
    how the prices are found."""
    if "properties" not in body:
        return {k: _with_step(v) if k in ("then", "else") else v for k, v in body.items()}
    props = {**body["properties"], **STEP_SETTINGS}
    if "shadow_pricing" in props:
        block = props["shadow_pricing"]
        props["shadow_pricing"] = {**block, "properties": {**block["properties"], **_SOLVE}}
    return {**body, "properties": props}


def _model_body(extensions: bool | str = True) -> dict:
    """The schema of a model's file: a core spec, or an extension's own `type: <ext>.<type>`, with the step's settings
    (extensions: every installed one, False for none, or the one type that is named)."""
    from .core.packages.extensions import spec_types

    body = _with_step(_PLAIN_MODEL)
    if extensions:
        one = extensions.partition(".")[0] if isinstance(extensions, str) else None
        for name, cls in sorted(spec_types(one).items(), reverse=True):
            if extensions is True or name == extensions:
                is_type = {"type": "object", "properties": {"type": {"const": name}}, "required": ["type"]}
                body = {"if": is_type, "then": _with_step(cls.SCHEMA), "else": body}
    return body


# ---------------------------------------------------------------- an extension's models.yaml
EXTENSION_MODELS = obj(
    {
        "models": {
            "type": "object",
            "additionalProperties": obj(
                {
                    "description": STR,
                    "spec": described(STR, "the model whose spec this one runs, unless the project gives another"),
                    "choosers": STR,
                    "filter": STR,
                    "as": AS,
                    "link": STR,
                    "kind": STR,
                    "with": ANY_MAP,
                },
                ("choosers",),
            ),
        }
    }
)

# ---------------------------------------------------------------- summaries.yaml
_FROM = {
    "from": described(STR, "the table it summarizes", "Rows of"),
    "where": described(EXPR, "the rows it takes", "Only where"),
}
SUMMARY = obj(
    {
        **_FROM,
        "description": described(STR, "one line, shown with its table", "What it is"),
        "share_of": described(STR, "shares of the rows by this column", "The share of each"),
        "within": described(NAMES, "shares add to 1 within each of these", "Within each"),
        "value": described(EXPR, "what bins: counts or stat: aggregates", "The number"),
        "bins": described(
            {"anyOf": [{"type": "array", "items": NUM, "minItems": 2}, obj({"start": NUM, "width": NUM}, ())]},
            "the edges of the ranges, or where they start and how wide each is",
            "Ranges",
        ),
        "by": described(NAMES, "one row for each of their values", "For each"),
        "stat": described(
            {"enum": ["count", "sum", "mean", "min", "max"]}, "what the number is of the rows", "What to work out"
        ),
        "python": described(
            STR,
            "module.function, which takes the tables under reads: and the summaries under summaries:",
            "A function that counts it",
        ),
        "reads": described(NAMES, "the tables that a python summary takes", "Tables it reads"),
        "summaries": described(
            NAMES, "other summaries of this package that a python summary takes", "Summaries it reads"
        ),
    }
)
TARGET = obj(
    {
        "file": described(
            STR, "a CSV beside summaries.yaml: the summary's group columns, then target", "File of the target"
        ),
        "tolerance": described(
            {"anyOf": [NUM, STR]},
            "how far the model may be from the target: a number in the value's unit (0.01 of a share is one "
            "percentage point) or a share of the target (5%)",
            "Close enough within",
        ),
        "source": described(STR, "where the numbers come from", "Where the numbers come from"),
        "value": described(
            STR, "the summary's column the target is for, when it is not the usual one", "The column to meet"
        ),
        "widen": described(
            BOOL,
            "whether a row with n and no tolerance of its own is held no tighter than twice its sampling error (true)",
            "Allow for a small survey",
        ),
        "warn": described(
            {"type": "array", "items": {"anyOf": [NUM, STR]}, "minItems": 2, "maxItems": 2},
            "the sampling errors a calibration warns of, and warns of strongly, as shares of the target: [25%, 50%]",
            "Warn of a small survey",
        ),
        "description": described(STR, "one line on the target", "What it is"),
    },
    ("file", "tolerance"),
)
NAMED = {"type": "object", "additionalProperties": {"anyOf": [SUMMARY, {"type": "null"}], "title": "Summary"}}
SUMMARIES = obj(
    {
        "summaries": described(NAMED, "by name; null takes away a summary of a project this one extends", "Summaries"),
        "targets": described(
            {"type": "object", "additionalProperties": {"anyOf": [TARGET, {"type": "null"}]}},
            "what a summary of the same name should be (docs/calibration.md)",
            "Targets",
        ),
    }
)

# constants.yaml: a name is a number, or a table of numbers keyed by code (core.tables.constants)
CONSTANTS = {
    "type": "object",
    "description": "named constants, read in specs and formulas as c.name: a number, a table of numbers by code, or a "
    "list to ask with in and not in",
    "additionalProperties": {
        "anyOf": [
            NUM,
            {"type": "object", "additionalProperties": NUM},
            {"type": "array", "items": {"type": ["number", "string"]}},
        ],
        "description": "a number, a table of numbers by code, or a list of numbers or words",
    },
}

# segments.yaml: the filters of each segment, by table (core.settings.segments)
SEGMENTS = {
    "type": "object",
    "description": "parts of the population, by name, which `choicegraph compare RUN --segment NAME` looks at",
    "additionalProperties": {
        "type": "object",
        "description": "a segment: a filter for each table it narrows, as households: income < 50000",
        "title": "Group of people",
        "properties": {"description": described(STR, "one line saying who is in the segment")},
        "additionalProperties": described(STR, "which rows of the table to keep, as income < 50000"),
        "minProperties": 1,
    },
}

# scenarios/<name>.yaml (core.settings.scenarios)
SCENARIO = obj(
    {
        "description": described(YEAR, "one line saying what the scenario is", "What it is"),
        "extends": described(YEAR, "the scenario that it starts from; without it, the project as it is", "Starts from"),
        "constants": {**CONSTANTS, "title": "Constants"},
        "coefficients": described(
            {"type": "object", "additionalProperties": _CHANGED},
            "coefficients it changes, by model: a few values, {coef_ivt[work]: -0.02}, or a CSV (name, index, value) beside "
            "this file with only the changed rows",
            "Coefficients",
        ),
        "specs": described(
            YEAR,
            "a folder beside this file with its own copy of some models' specs and their coefficients, laid out as packages/: "
            "FOLDER/PACKAGE/models/STEP.yaml; read in place of the project's",
            "Specs of its own",
        ),
        "inputs": described(
            {"type": "object", "additionalProperties": _INPUT},
            "what changes in inputs:, by table: another file, or only the keys that change",
            "Files of the tables",
        ),
        "skims": {
            "anyOf": [described(STR, "the skim store folder"), obj(_SKIM_KEYS), _SKIM_LIST],
            "description": "the skims, replacing the project's whole; times: alone scales some of the project's own",
            "title": "Skims",
        },
        "options": described(ANY_MAP, "options of the project", "Options"),
        "groups": described(
            {
                "type": "object",
                "additionalProperties": obj(
                    {
                        "constants": described(
                            {"type": "object", "additionalProperties": NUM},
                            "constants that have another value for these people, by name",
                            "Constants",
                        ),
                        "skims": described(
                            obj({"times": _SKIM_KEYS["times"]}),
                            "the skims that these people read times a number, in place of everybody's",
                            "Skims",
                        ),
                    }
                ),
            },
            "what changes for a part of the people alone, by the name of its segment in segments.yaml, such as "
            '{over_65: {skims: {times: {"*_FAR": 0}}}}; who is in two has the numbers of the first',
            "Groups of people",
        ),
        "steps": described(
            {
                "type": "object",
                "additionalProperties": obj(
                    {
                        "shadow_pricing": described(
                            {"anyOf": [{"type": "null"}, obj(_SOLVE)]},
                            "what changes in how the model's shadow prices are found: a method: with its own defaults, "
                            "another number for a setting, or null to find none",
                            "Shadow prices",
                        )
                    }
                ),
            },
            "how the shadow prices of a model are found, by its step, such as {school_location: {shadow_pricing: {method: "
            "daysim}}}; a scenario changes nothing else of a step",
            "Shadow pricing",
        ),
        "parts": described(
            {
                "type": "object",
                "additionalProperties": {"anyOf": [STR, {"type": "array", "items": STR, "minItems": 1}]},
            },
            "names for what the scenario changes, for compare --parts: a name, and the change it stands for or a list of those "
            "that belong together, such as {dearer driving: costPerMile}",
            "Parts",
        ),
    }
)

# studies/<name>.yaml (core.settings.studies)
_END = {"type": ["number", "string"]}
_RANGE = {
    "type": "object",
    "minProperties": 1,
    "additionalProperties": False,
    "properties": {
        "from": described(
            _END, "the lowest: a percent with its sign (-20%), a change from the project's own value, or a value"
        ),
        "to": described(_END, "the highest, as from:"),
        "likely": described(_END, "the likeliest, between from: and to:"),
        "sd": described(
            _END, "the standard deviation of a bell curve around the project's own value: 10%, or a plain number"
        ),
        "mean": described(_END, "the middle of the bell curve, when it is not the project's own value"),
        "values": described({"type": "array", "minItems": 2}, "one of these, each as likely"),
        "name": described(STR, "what the results call this input"),
        "as": described(STR, "the input that this entry moves with, instead of a range: the same percent in every run"),
    },
}
_RANGES = {"type": "object", "additionalProperties": _RANGE}
STUDY = obj(
    {
        "description": described(STR, "the question the study answers", "The question"),
        "runs": described(
            {"type": "integer", "minimum": 1}, "how many draws to run, besides the project as it is", "Runs"
        ),
        "scenarios": described(
            {"type": "array", "items": YEAR}, "scenarios to run with the same draws too", "Scenarios"
        ),
        "vary": described(
            obj(
                {
                    "constants": described(
                        _RANGES, "constants, by name; one number of a table as name[key]", "Constants that vary"
                    ),
                    "skims": described(
                        _RANGES,
                        "skims by name without the period (* any text, a|b either), by a percent",
                        "Skims that vary",
                    ),
                    "coefficients": described(
                        {"type": "object", "additionalProperties": _RANGES},
                        "by model, its coefficients: a name for all its rows, or name[key/alternative]",
                        "Coefficients that vary",
                    ),
                    "options": described(_RANGES, "options of the project, each with values:", "Options that vary"),
                    "estimations": described(
                        {"type": "array", "items": STR},
                        "estimations whose coefficients are drawn together, by the errors of the fit",
                        "Estimations it draws from",
                    ),
                },
            ),
            "what varies from run to run, under the headings of a scenario file",
            "What varies",
        ),
        "keep": described(
            {"enum": ["results", "runs"]}, "results (the default) keeps each run's results only", "What to keep"
        ),
    },
    ("runs", "vary"),
)

# ---------------------------------------------------------------- estimation.yaml and <spec>.parameters.yaml
# the keys of core.settings.parameters.parse and core.estimation.estimation_file.read (a test holds them equal)
_ROW = {
    "anyOf": [STR, obj({"re": described(STR, "a regular expression, searched for in name[key/alternative]")}, ("re",))]
}
_ROWS = {
    "anyOf": [*_ROW["anyOf"], {"type": "array", "items": _ROW, "minItems": 1}],
    "description": "coefficients as the spec reads them: name, name[key/alternative] with * and a|b, {re: expression}, "
    "or a list of these",
}
_MODEL_ROWS = {"type": "object", "additionalProperties": _ROWS}
_BY = ("name", "index", "alt")
_ENTRY = obj(
    {
        "rows": described(
            _MODEL_ROWS, "a model and its coefficients that the entry fits, such as {tour_mode: b_cost}", "Coefficients"
        ),
        "group": {
            "anyOf": [{"enum": ["one", "each", *_BY]}, {"type": "array", "items": {"enum": [*_BY]}}],
            "description": "one (the default): one number for all the cells; each: a number for every cell; name, index "
            "or alt, or a list of them: a number for each of their values",
            "title": "How many numbers",
        },
        "move": {
            "type": "array",
            "items": NUM,
            "minItems": 2,
            "maxItems": 2,
            "description": "how far the number may go from the value now: [lowest, highest], such as [-2, 2]",
            "title": "How far it may move",
        },
        "bounds": {
            "type": ["array", "null"],
            "items": {"type": ["number", "null"]},
            "minItems": 2,
            "maxItems": 2,
            "description": "where the value itself must stay: [lowest, highest], null for an open end",
            "title": "Where it must stay",
        },
        "keep_sign": described(BOOL, "true: no cell crosses 0", "Keep its sign"),
        "name": described(STR, "how the report calls the number", "Name in the report"),
    },
    ("rows",),
)
_FITTED = {
    "parameters": {
        "anyOf": [{"type": "array", "items": _ENTRY}, _ENTRY, {"type": "null"}],
        "description": "the coefficients to fit: a list of entries with rows:",
        "title": "What is fitted",
    },
    "fixed": {
        "type": ["object", "null"],
        "additionalProperties": _ROWS,
        "description": "a model and its coefficients that keep their values",
        "title": "What stays",
    },
}
PARAMETERS = obj(_FITTED)
_COLUMN = {"type": "string", "pattern": r"^\w+\.\w+$"}
_ESTIMATED = obj(
    {
        "observed": described(
            _COLUMN,
            "the column that holds the choice, as table.column; the one the model writes by default",
            "What people chose",
        ),
        "weight": described(_COLUMN, "the column that weights each chooser, as table.column", "Counts for"),
        "sample": {
            "type": "integer",
            "minimum": 1,
            "description": "how many zones each chooser draws, for a destination model; every zone by default",
            "title": "Zones for each person",
        },
    }
)
ESTIMATION = obj(
    {
        "description": described(STR, "one line, kept with the fitted numbers", "What it is for"),
        "survey": described(STR, "the project folder of the survey's tables, from this file's folder", "The survey"),
        "models": {
            "type": "object",
            "additionalProperties": {
                "anyOf": [_ESTIMATED, {"type": "null"}],
                "description": "where the survey has the model's choice (observed, weight, sample), or nothing",
            },
            "description": "the models to fit, in order: each reads the new values of those before it",
            "title": "The models to fit",
        },
        **_FITTED,
        "min_choosers": {
            "type": "integer",
            "minimum": 1,
            "description": "a coefficient is fitted when this many choosers ask for a higher value and for a lower one "
            "(10 by default)",
            "title": "Choices a number needs",
        },
        "hold_size_unit": described(
            BOOL,
            "one weight in the size of a zone keeps its value, as the unit of the others (true by default)",
            "Keep one size weight",
        ),
    },
    ("survey", "models"),
)

# ---------------------------------------------------------------- calibration.yaml
# the keys of core.settings.calibration.parse and the options of its methods (a test holds them equal)
_ABOVE_0 = {"type": "number", "exclusiveMinimum": 0}
_TUNED = {"type": ["number", "null"], "exclusiveMinimum": 0}
_ONE = {"type": ["string", "number", "boolean"]}
_LINK = {
    "anyOf": [
        STR,
        obj(
            {
                "target": described(STR, "a target of this file"),
                "where": {
                    "type": "object",
                    "additionalProperties": {"anyOf": [_ONE, {"type": "array", "items": _ONE, "minItems": 1}]},
                    "description": "only the rows with these values, {column: value} or {column: [values]}",
                },
                "direction": described(
                    {"enum": ["up", "down"]},
                    "up (the default): a higher coefficient raises the rows; down: it lowers them",
                ),
                "damping": described(_ABOVE_0, "in place of the method's, for this entry: above 0 and at most 1"),
            },
            ("target",),
        ),
    ],
    "description": "the target that the entry moves, for method: log_ratio and for a target counted from each rerun: its "
    "name, or {target:, where:, direction:, damping:}",
    "title": "The target it moves",
}
_MOVED = {**_ENTRY, "properties": {**_ENTRY["properties"], "link": _LINK}}
_GOAL = obj(
    {
        "summary": described(
            SUMMARY, "the summary to meet, as summaries.yaml writes one, when it is not there", "The summary to meet"
        ),
        "file": described(
            STR, "a CSV beside calibration.yaml: the summary's group columns, then target", "File of the target"
        ),
        "counts": described(
            STR,
            "a CSV of traffic counts beside calibration.yaml: link_id, period, count. The road assignment's vehicles stand beside them",
            "File of traffic counts",
        ),
        "by": described(
            NAMES,
            "columns of the file of counts: the rows of one name are added up (each row alone)",
            "Add counts up by",
        ),
        **{k: TARGET["properties"][k] for k in ("tolerance", "value", "source", "widen", "warn")},
        "loss": described({"enum": ["squared", "absolute"]}, "how a gap counts (squared)", "How a gap counts"),
        "objective": described(BOOL, "false: only reported against its target, before and after", "Must be met"),
        "weight": described(_ABOVE_0, "how much its rows count beside those of the other targets (1)", "Weight"),
    }
)
_METHODS = {
    "newton": {
        "max_calls": described(INT, "model calls that the moves of a solve may take (60)", "Model calls at most")
    },
    "log_ratio": {
        "damping": described(
            _ABOVE_0,
            "the share of ln(target / model) that a coefficient moves by, at most 1 (1)",
            "How much of the gap to close",
        ),
        "iterations": described(INT, "steps of a solve at most (20)", "Steps at most"),
    },
    "spsa": {
        "iterations": described(INT, "steps of a solve, two evaluations each (100)", "Steps"),
        "a": described(_TUNED, "the step gain; left out, the warm-up sets it"),
        "c": described(_ABOVE_0, "the size of the nudge (0.1)"),
        "A": described(_TUNED, "holds the first steps back (a tenth of iterations)"),
        "alpha": described(_ABOVE_0, "how fast the step shrinks (0.602)"),
        "gamma": described(_ABOVE_0, "how fast the nudge shrinks (0.101)"),
        "warm_up": described(INT, "gradient estimates that the tuning of a averages (5)"),
        "first_step": described(_ABOVE_0, "what the tuned first steps move a coefficient by (0.1)"),
        "per_parameter": described(BOOL, "true: a coefficient that does less to the targets is moved by more"),
        "seed": described(INT, "of the random directions (0)", "Random seed"),
    },
}
CALIBRATION = obj(
    {
        "description": described(STR, "one line, kept in the scenario and the report", "What it is for"),
        "run": described(
            obj(
                {
                    "flow": described(
                        STR,
                        "the flow of project.yaml's run: that a pass runs, when it is not the first",
                        "The flow to run",
                    ),
                    "through": described(STR, "the model that a pass stops after", "Stop after"),
                }
            ),
            "how much of the model a pass runs again",
            "What a pass runs",
        ),
        "targets": {
            "anyOf": [
                {"type": "array", "items": STR},
                {"type": "object", "additionalProperties": {"anyOf": [_GOAL, {"type": "null"}]}},
            ],
            "description": "what to meet: summaries that have a target in summaries.yaml, as a list of names, or a mapping of "
            "names to settings (file:, tolerance:, summary:, weight:)",
            "title": "Targets",
        },
        "parameters": {
            "anyOf": [{"type": "array", "items": _MOVED}, _MOVED, {"type": "null"}],
            "description": "the coefficients that may move: a list of entries with rows:",
            "title": "Coefficients to adjust",
        },
        "survey": {
            "anyOf": [
                STR,
                obj(
                    {
                        "project": described(
                            STR, "the project folder of the survey's tables, from this file's folder", "The survey"
                        ),
                        "weights": described(
                            {"type": "object", "additionalProperties": {"type": ["string", "number"]}},
                            "a table and the column that holds its weights, as {tours: tour_weight}, or one number",
                            "What each row counts for",
                        ),
                    },
                    ("project",),
                ),
            ],
            "description": "the survey that a target with tolerance: and no file: is worked out from: its project folder, or "
            "{project:, weights:}",
            "title": "The survey",
        },
        "watch": described(NAMES, "summaries to report before and after, with no target", "Also report"),
        "passes": described(
            {"type": "integer", "minimum": 1}, "how many times it runs the models again at most (6)", "Passes at most"
        ),
        "method": {
            "anyOf": [
                {"enum": [*_METHODS]},
                obj({"use": {"enum": [*_METHODS]}, **{name: obj(options) for name, options in _METHODS.items()}}),
            ],
            "description": "how the moves are found: newton (the default), log_ratio or spsa, or {use: spsa, spsa: {its options}}",
            "title": "Method",
        },
    },
    ("targets", "parameters"),
)

# ---------------------------------------------------------------- validation.yaml
_MEASURE = obj(
    {
        **{k: _GOAL["properties"][k] for k in ("summary", "by", "value", "source", "widen", "warn")},
        "file": described(
            STR, "a CSV beside validation.yaml: the summary's group columns, then target", "File of observed values"
        ),
        "counts": described(
            STR,
            "a CSV of traffic counts beside validation.yaml: link_id, period, count",
            "File of traffic counts",
        ),
        "survey": CALIBRATION["properties"]["survey"],
        "tolerance": described(
            {"type": ["number", "string"]},
            "how far a row may be from what was observed: 0.02, 5%, or for counts geh 5",
            "Limit of a row",
        ),
        "rmse": described(
            {"type": ["number", "string"]},
            "the most the RMSE may be, as a share of the mean count: 40%",
            "RMSE at most",
        ),
        "at_least": described(
            {"type": ["number", "string"]},
            "the share of rows that must be inside (all of them)",
            "Share of rows inside",
        ),
        "used": described(BOOL, "true: a calibration or estimation used these data", "Used in calibration"),
    }
)
VALIDATION = obj(
    {
        "description": described(STR, "one line, shown in the report", "What it is for"),
        "run": described(STR, "the saved run that is read (base)", "Saved run"),
        "measures": {
            "type": "object",
            "additionalProperties": _MEASURE,
            "description": "what the base run is held against: a name for each, with its data and its limits",
            "title": "Measures",
        },
    },
    ("measures",),
)

# ---------------------------------------------------------------- local.yaml
# the keys of core.settings.local.read (a test holds them equal)
LOCAL = obj(
    {
        "inputs_dir": described(
            or_null(STR),
            "the folder of the input files, in place of inputs/ in the project",
            "Folder of the input files",
        ),
        "skims_dir": described(
            or_null(STR), "the folder of the skim stores, in place of the inputs folder", "Folder of the skims"
        ),
        "runs_dir": described(
            or_null(STR), "the folder of the runs, in place of runs/ in the project", "Folder of the runs"
        ),
        "memory": described(
            {"type": ["number", "string", "null"]},
            "the memory a run may use: 16 or 16GB, or 80% of the machine's",
            "Memory a run may use",
        ),
        "cores": described(
            {"type": ["integer", "null"], "minimum": 1}, "the cores a run may use (every one)", "Processor cores"
        ),
        "max_workers": described(
            {"type": ["integer", "null"], "minimum": 1},
            "the most blocks of households at once, as `choicegraph tune` found it",
            "Most blocks at once",
        ),
        "max_workers_cores": described(
            {"type": ["integer", "null"], "minimum": 1},
            "the machine's cores when max_workers: was found; on another number it is not used",
            "Cores when tuned",
        ),
        "chunk_mb": {**CHUNK_MB, "title": "Memory for one chunk of a model"},
        "heartbeat": described(
            {"type": ["number", "null"], "minimum": 0},
            "seconds between the lines in which a run in blocks says how far it is (120; 0 for none)",
            "Say how far a run in blocks is every",
        ),
        "sample": {**PROJECT["properties"]["sample"], "title": "Households here"},
        "options": {**PROJECT["properties"]["options"], "title": "Options here"},
    }
)

_BODIES = {
    "project": PROJECT,
    "local": LOCAL,
    "package": PACKAGE,
    "entities": ENTITIES_FILE,
    "extension_models": EXTENSION_MODELS,
    "summaries": SUMMARIES,
    "constants": CONSTANTS,
    "segments": SEGMENTS,
    "scenario": SCENARIO,
    "study": STUDY,
    "calibration": CALIBRATION,
    "estimation": ESTIMATION,
    "parameters": PARAMETERS,
    "validation": VALIDATION,
}
TITLES = {
    "project": "choicegraph project.yaml",
    "local": "choicegraph local.yaml: this machine's settings",
    "package": "choicegraph package.yaml",
    "entities": "choicegraph entities.yaml",
    "model": "choicegraph model file: a step's settings and its spec",
    "extension_models": "choicegraph extension models.yaml",
    "summaries": "choicegraph summaries.yaml",
    "constants": "choicegraph constants.yaml",
    "segments": "choicegraph segments.yaml",
    "scenario": "choicegraph scenario: scenarios/<name>.yaml",
    "study": "choicegraph study: studies/<name>.yaml",
    "calibration": "choicegraph calibration: calibrations/<name>/calibration.yaml",
    "estimation": "choicegraph estimation.yaml",
    "parameters": "choicegraph parameters file: which coefficients of a spec an estimation fits",
    "validation": "choicegraph validation: validation/validation.yaml",
}


def schema(kind: str) -> dict:
    """The JSON Schema for one kind of file."""
    body = {"anyOf": [STEP_FILE, _model_body()]} if kind == "model" else _BODIES[kind]
    return {"$schema": DRAFT, "title": TITLES[kind], **body}


# ---------------------------------------------------------------- checking
_TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "null": type(None),
}


def _is(value, t: str) -> bool:
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, _TYPES[t])


_A = {"object": "a mapping", "array": "a list", "integer": "an integer", "null": "empty"}  # a type in a message


def _kind_of(value) -> str:
    for t in ("null", "boolean", "integer", "number", "string", "array", "object"):
        if _is(value, t):
            return _A.get(t, f"a {t}")
    return type(value).__name__


def _path(path: tuple) -> str:
    out = ""
    for p in path:
        out += f"[{p}]" if isinstance(p, int) else (f".{p}" if out else str(p))
    return out


class Slip(NamedTuple):
    """One way a value breaks its schema."""

    path: tuple
    says: str
    shape: bool = False  # it is of another type than its key takes, or has no key that it needs
    empty: bool = False  # it is a block with nothing in it (options: with every line below it commented out)

    def __str__(self) -> str:
        return f"{_path(self.path)}: {self.says}" if self.path else self.says


def _problems(value, s: dict, path: tuple) -> list[Slip]:
    """Each way value breaks schema s."""
    if "if" in s:
        branch = s["then"] if not _problems(value, s["if"], path) else s.get("else", {})
        return _problems(value, branch, path)
    if "anyOf" in s:
        tries = [_problems(value, b, path) for b in s["anyOf"]]
        if any(not t for t in tries):
            return []
        # report the form whose required keys (or type) the value has, else name the forms
        fits = [t for b, t in zip(s["anyOf"], tries, strict=True) if _fits(value, b)]
        if len(fits) == 1:
            return fits[0]
        got = "" if fits else f", got {_kind_of(value)}"
        says = f"{s['description']}{got}" if "description" in s else f"{_kind_of(value)} {NO_FORM}"
        return [Slip(path, says, not fits, any(_left_empty(value, b) for b in s["anyOf"]))]
    out: list[Slip] = []
    if "const" in s and value != s["const"]:
        return [Slip(path, f"must be {s['const']!r}")]
    if "enum" in s and not any(value == e and type(value) is type(e) for e in s["enum"]):
        wrong = not any(type(value) is type(e) for e in s["enum"])
        return [Slip(path, f"{value!r} is not one of {list(s['enum'])}", wrong)]
    types = s.get("type")
    if types is not None:
        types = [types] if isinstance(types, str) else types
        if not any(_is(value, t) for t in types):
            names = " or ".join(_A.get(t, f"a {t}") for t in types)
            hint = f": {s['description']}" if "description" in s else ""
            return [Slip(path, f"expected {names}, got {_kind_of(value)}{hint}", True, _left_empty(value, s))]
    if _is(value, "number"):
        if "minimum" in s and value < s["minimum"]:
            out.append(Slip(path, f"must be {s['minimum']} or more"))
        if "exclusiveMinimum" in s and value <= s["exclusiveMinimum"]:
            out.append(Slip(path, f"must be above {s['exclusiveMinimum']}"))
    if isinstance(value, str) and "pattern" in s:
        import re

        if not re.match(s["pattern"], value):
            out.append(Slip(path, s.get("description") or f"{value!r} is not in the expected form"))
    if isinstance(value, dict):
        props = s.get("properties") or {}
        for k in s.get("required") or []:
            if k not in value:
                out.append(Slip(path, f"needs {k}:", True))
        extra = s.get("additionalProperties", True)
        for k, v in value.items():
            k = str(k)
            if k in props:
                out += _problems(v, props[k], (*path, k))
            elif extra is False:
                allowed = f"; {_path(path) or 'the file'} takes {', '.join(sorted(props))}"
                out.append(Slip((*path, k), f"unknown key {k!r}{near(k, props, allowed)}"))
            elif isinstance(extra, dict):
                out += _problems(v, extra, (*path, k))
    if isinstance(value, list) and len(value) < s.get("minItems", 0):
        out.append(Slip(path, f"needs at least {s['minItems']} item{'s' if s['minItems'] > 1 else ''}"))
    if isinstance(value, list) and len(value) > s.get("maxItems", len(value)):
        out.append(Slip(path, f"takes {s['maxItems']} items, not {len(value)}"))
    if isinstance(value, list) and isinstance(s.get("items"), dict):
        for i, v in enumerate(value):
            out += _problems(v, s["items"], (*path, i))
    return out


def _left_empty(value, s: dict) -> bool:
    """Whether value is a block with nothing in it, where s takes a mapping or a list."""
    return value is None and s.get("type") in ("object", "array") and "required" not in s


def _fits(value, s: dict) -> bool:
    """Whether value is the form s describes, before its details are checked."""
    if "required" in s and isinstance(value, dict):
        return all(k in value for k in s["required"])
    t = s.get("type")
    return t is not None and any(_is(value, x) for x in ([t] if isinstance(t, str) else t))


def _slips(data, kind: str) -> list[Slip]:
    data = {} if data is None else data
    if kind == "model" and isinstance(data, dict) and data and not set(split_step(data)[1]) - {"classes"}:
        body = STEP_FILE
    elif kind == "model":  # only the extension the spec's type names is loaded
        own = data.get("type") if isinstance(data, dict) else None
        body = _model_body(own if isinstance(own, str) and "." in own else False)
    else:
        body = _BODIES[kind]
    return _problems(data, body, ())


def problems(data, kind: str) -> list[str]:
    """How data, a parsed YAML file of this kind, breaks its schema: one line each,
    starting with the key's dotted path."""
    return [str(s) for s in _slips(data, kind)]


@functools.lru_cache(maxsize=512)
def _of_file(path: Path, text: str, kind: str) -> list[Slip]:
    """How a file with this text breaks its schema, worked out once: what reads the file asks first, then check."""
    if kind == "step":  # a file with something else than a spec below the step's settings (write_tables' tables)
        return [s for s in _of_file(path, text, "model") if s.path and s.path[0] in STEP_KEYS]
    return _slips(parsed(path, text), kind)


def expect(path: Path, text: str, kind: str) -> None:
    """The file is about to be read as one of this kind: a value of another type than its key takes, or a mapping
    without a key it needs, is a SpecError with its file and line. The reader's own error goes first (`yaml_lines.hold`),
    so a reader may take the shape of what it reads for granted. A block left empty is an error only to a reader that
    does not take it as not written."""
    for s in _of_file(path, text, kind):
        if s.shape:
            hold(located(SpecError(str(s)), [path]), sure=not s.empty)


def check(path: str | Path, kind: str) -> list[str]:
    """The schema problems of one file, each starting with file:line."""
    path = Path(path)
    try:
        found = _of_file(path, path.read_text(encoding="utf-8"), kind)
    except SpecError as exc:  # not valid YAML
        return [str(exc)]
    return [str(located(SpecError(str(s)), [path])) for s in found]


# ---------------------------------------------------------------- writing for editors
# files of a package's models/ that are not model specs, by the names the starters give them
NOT_MODELS = ("summaries.yaml", "write_tables.yaml", "trip_matrices.yaml", "classes.yaml", "*.parameters.yaml")
GLOBS = {
    "project": ["**/project.yaml"],
    "local": ["**/local.yaml"],
    "package": ["**/package.yaml"],
    "entities": ["**/entities.yaml"],
    "model": ["**/models/**/*.yaml", *(f"!**/models/**/{name}" for name in NOT_MODELS)],
    "extension_models": [],
    "summaries": ["**/models/summaries.yaml"],
    "constants": ["**/constants.yaml"],
    "segments": ["**/segments.yaml"],
    "scenario": ["**/scenarios/*.yaml"],
    "study": ["**/studies/*.yaml"],
    "calibration": ["**/calibrations/*/calibration.yaml"],
    "estimation": ["**/estimations/*/estimation.yaml"],
    "parameters": ["**/*.parameters.yaml"],
    "validation": ["**/validation/validation.yaml"],
}


def write(folder: str | Path) -> dict[str, Path]:
    """Write every kind's schema as <kind>.schema.json into folder."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    for kind in KINDS:
        f = folder / f"{kind}.schema.json"
        f.write_text(json.dumps(schema(kind), indent=2) + "\n", encoding="utf-8")
        out[kind] = f
    return out


def vscode_settings(project: str | Path, files: dict[str, Path]) -> dict:
    """The yaml.schemas setting of VS Code's YAML extension for these schema files."""
    project = Path(project).resolve()
    out = {}
    for kind, f in files.items():
        if GLOBS[kind]:
            f = f.resolve()
            out[f.relative_to(project).as_posix() if f.is_relative_to(project) else str(f)] = GLOBS[kind]
    return {"yaml.schemas": out}
