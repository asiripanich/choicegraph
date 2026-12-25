"""ActivitySim's cdap: its individual spec, interaction coefficients and fixed proportions as the
four files of the extension's `activitysim.joint` kind.

- cdap_indiv.yaml: INDIV_AND_HHSIZE1_SPEC, a multinomial logit of M, N and H for each person.
- cdap.yaml: the household model, with an `interactions:` row for each row of
  INTERACTION_COEFFICIENTS (`H,124,coef` is the types [1, 2, 4]; `M,***,coef` is every one of a
  three-person household).
- cdap_extra.yaml: members beyond the first five take FIXED_RELATIVE_PROPORTIONS_SPEC as log shares.
- cdap.csv: every coefficient these use.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import polars as pl

from . import spec as imp, ties
from .coefficients import Coefficients
from .configs import Configs, extension_yaml
from .folder import ModelsFolder
from .translator import ImportError_, Translator


def interactions(csv: Path) -> list[dict]:
    """INTERACTION_COEFFICIENTS rows as the kind's `interactions:` entries."""
    out: list[dict] = []
    for line in csv.read_text().splitlines()[1:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        alt, kind, coef = (c.strip() for c in line.split(",")[:3])
        if re.fullmatch(r"\d+", kind):
            out.append({"alt": alt, "types": [int(c) for c in kind], "coef": coef})
        elif re.fullmatch(r"\*+", kind):
            out.append({"alt": alt, "all_members": len(kind), "coef": coef})
        else:
            raise ImportError_(f"cdap interaction {kind!r} of {coef}")
    return out


def fixed_proportions(csv: Path, constants: dict, names: dict) -> dict:
    """FIXED_RELATIVE_PROPORTIONS_SPEC as a spec of log shares: a person's alternative is
    chosen in proportion to the row that its expression selects."""
    df = imp.read_spec(csv)
    translator = Translator(constants, names)
    alts = [c for c in df.columns if c not in ("Description", "Expression")]
    attributes, availability = {}, {}
    for alt in alts:
        terms = []
        for row in df.iter_rows(named=True):
            value = (row[alt] or "").strip()
            if value in ("", "0", "0.0"):
                continue
            cond = ast.unparse(translator.translate(row["Expression"]))
            terms.append(f"{value} * ({cond})")
        total = " + ".join(terms) or "0"
        attributes[alt] = {"fixed": f"log(max({total}, 1e-300))"}
        availability[alt] = total
    return {
        "model": "cdap_extra",
        "type": "mnl",
        "unit": "persons",
        "coefficients": "cdap.csv",
        "alternatives": alts,
        "attributes": attributes,
        "utilities": ["fixed"],
        "availability": availability,
    }


def _flags() -> set[str]:
    """The persons columns a model writes as a yes or no for its choosers only (work_from_home): null for the rest."""
    return {
        str(col)
        for entry in extension_yaml("models.yaml")["models"].values()
        if isinstance(entry.get("as"), dict) and entry.get("choosers") == "persons"
        for col in entry["as"]
    }


def _flag_reads(spec: dict) -> dict:
    """chooser.work_from_home as `chooser.work_from_home == True`: ActivitySim has False for a person the model did
    not choose for, and here the column is missing there (the way SANDAG's cdap specs read it)."""
    read = re.compile(rf"\bchooser\.({'|'.join(sorted(_flags()))})\b(?! ==)")
    return imp.change_strings(spec, lambda text: read.sub(r"(chooser.\1 == True)", text))


def import_cdap(
    yml: dict, cfgs: Configs, *, constants: dict, names: dict, folder: ModelsFolder
) -> tuple[imp.Imported, int, dict]:
    """Put cdap.yaml, cdap_indiv.yaml, cdap_extra.yaml and cdap.csv into `folder`.

    Returns the individual model's Imported (rows and skipped rows for the report), how many
    interaction rows there are, and the step's `with:`."""
    indiv_csv = cfgs.path(yml["INDIV_AND_HHSIZE1_SPEC"])
    coef_csv = cfgs.path(yml["COEFFICIENTS"])
    inter_csv = cfgs.path(
        yml.get("INTERACTION_COEFFICIENTS", "cdap_interaction_coefficients.csv")
    )  # ActivitySim's default name
    if indiv_csv is None or coef_csv is None or inter_csv is None:
        raise ImportError_("cdap needs INDIV_AND_HHSIZE1_SPEC, COEFFICIENTS and INTERACTION_COEFFICIENTS files")
    coefs = Coefficients.read(coef_csv)
    indiv = imp.import_spec(
        imp.read_spec(indiv_csv),
        coefs,
        model="cdap_indiv",
        unit="persons",
        constants=constants,
        names=names,
        header="from ActivitySim's cdap_indiv_and_hhsize1.csv",
    )
    indiv.yaml["coefficients"] = "cdap.csv"
    if "orig." in str(indiv.yaml):  # zone columns of the person's home zone
        indiv.insert({"od": {"orig": "chooser.home_zone_id"}})
    rows = interactions(inter_csv)
    numbered: set[str] = set()  # the coefficients named for a number: fixed
    for r in rows:  # a coefficient cell that is a number (MWCOG) is its own named coefficient
        if re.fullmatch(r"[-+]?\d*\.?\d+(e[-+]?\d+)?", r["coef"], re.IGNORECASE):
            name = "coef_" + r["coef"].replace("-", "neg").replace("+", "").replace(".", "_")
            coefs.values[name] = float(r["coef"])
            numbered.add(name)
            r["coef"] = name
    shared = pl.DataFrame(
        [{"name": r["coef"], "index": "", "value": coefs.value(r["coef"])} for r in rows if r["coef"] in coefs]
        + [{"name": c, "index": "", "value": v} for c, v in coefs.values.items() if c.startswith("coef_joint")],
        schema={"name": pl.String, "index": pl.String, "value": pl.Float64},
    ).unique(subset=["name"], keep="first", maintain_order=True)
    table = pl.concat(
        [indiv.coefficients, shared.filter(~pl.col("name").is_in(indiv.coefficients["name"].implode()))], how="diagonal"
    )
    folder.add_file("cdap.csv", table)
    indiv.coefficients = table  # the one file the spec and the interactions share
    more = [n for n in shared["name"] if n not in set(indiv.sources["name"])]
    more_sources = ties.records((n, "", "", n, n in coefs.held or n in numbered) for n in more)
    indiv.sources = pl.concat([indiv.sources, more_sources])
    folder.add("cdap_indiv", _flag_reads(indiv.yaml), indiv.header)
    persons = yml.get("PERSON_TYPE_MAP") or {}
    members = {
        "model": "cdap",
        "type": "activitysim.joint",
        "group": "household",
        "member": "person_id",
        "order": "cdap_rank",
        "member_type": "ptype",
        "member_alternatives": ["M", "N", "H"],
        "max_members": 5,
        "max_cardinality": 3,
        "member_model": "cdap_indiv.yaml",
        "overflow_model": "cdap_extra.yaml",
        "interactions_min_group": 2,
        "coefficients": "cdap.csv",
        "interactions": rows,
    }
    folder.add("cdap", members)
    prop_csv = cfgs.path(yml.get("FIXED_RELATIVE_PROPORTIONS_SPEC"))
    if prop_csv is not None:
        folder.add("cdap_extra", _flag_reads(fixed_proportions(prop_csv, constants, names)))
    return indiv, len(rows), {"workers": persons.get("WORKER") or [], "children": persons.get("CHILD") or []}
