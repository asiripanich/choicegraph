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
from .configs import Configs, extension_yaml, read_table
from .folder import ModelsFolder
from .tables import reasons
from .translator import ImportError_, Translator


def interactions(csv: Path) -> list[dict]:
    """INTERACTION_COEFFICIENTS rows as the kind's `interactions:` entries."""
    out: list[dict] = []
    columns = ("activity", "interaction_ptypes", "coefficient")
    for row in read_table(csv, *columns).select(columns).iter_rows():
        alt, kind, coef = ((cell or "").strip() for cell in row)
        if not any((alt, kind, coef)):
            continue
        if re.fullmatch(r"\d+", kind):
            out.append({"alt": alt, "types": [int(c) for c in kind], "coef": coef})
        elif re.fullmatch(r"\*+", kind):
            out.append({"alt": alt, "all_members": len(kind), "coef": coef})
        else:
            raise ImportError_(f"cdap interaction {kind!r} of {coef}")
    return out


def fixed_proportions(csv: Path, constants: dict, names: dict, kinds: dict[str, str] | None = None) -> dict:
    """FIXED_RELATIVE_PROPORTIONS_SPEC as a spec of log shares: a person's alternative is
    chosen in proportion to the row that its expression selects."""
    df = read_table(csv, "Expression")
    translator = Translator(constants, names, kinds=kinds)
    alts = [c for c in df.columns if c not in ("Label", "Description", "Expression")]
    attributes, availability = {}, {}
    for alt in alts:
        terms = []
        for row in df.iter_rows(named=True):
            value = (row[alt] or "").strip()
            if value in ("", "0", "0.0") or not row["Expression"]:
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
    read = re.compile(rf"(?<!isnull\()\bchooser\.({'|'.join(sorted(_flags()))})\b(?! ==)")
    return imp.change_strings(spec, lambda text: read.sub(r"(chooser.\1 == True)", text))


def import_cdap(
    yml: dict,
    cfgs: Configs,
    *,
    constants: dict,
    names: dict,
    kinds: dict[str, str],
    blanks: set[str],
    folder: ModelsFolder,
) -> tuple[imp.Imported, int, dict]:
    """Put cdap.yaml, cdap_indiv.yaml, cdap_extra.yaml and cdap.csv into `folder`.

    Returns the individual model's Imported (rows and skipped rows for the report), how many
    interaction rows there are, and the step's `with:`."""
    indiv_csv, coef_csv = cfgs.file(yml.get("INDIV_AND_HHSIZE1_SPEC")), cfgs.file(yml.get("COEFFICIENTS"))
    inter_csv, prop_csv = (  # with ActivitySim's default names
        cfgs.file(yml.get(key, f"cdap_{key.removesuffix('_SPEC').lower()}.csv"))
        for key in ("INTERACTION_COEFFICIENTS", "FIXED_RELATIVE_PROPORTIONS_SPEC")
    )
    if indiv_csv is None or coef_csv is None or inter_csv is None or prop_csv is None:
        raise ImportError_("cdap.yaml has no INDIV_AND_HHSIZE1_SPEC or no COEFFICIENTS")
    coefs = Coefficients.read(coef_csv)
    indiv = imp.import_spec(
        read_table(indiv_csv, "Expression"),
        coefs,
        model="cdap_indiv",
        unit="persons",
        constants=constants,
        names=names,
        kinds=kinds,
        blanks=blanks,
        header="from ActivitySim's cdap_indiv_and_hhsize1.csv",
    )
    indiv.yaml["coefficients"] = "cdap.csv"
    if indiv.skipped:
        indiv.yaml["not_imported"] = reasons(indiv.skipped)
    if "orig." in str(indiv.yaml):  # zone columns of the person's home zone
        indiv.insert({"od": {"orig": "chooser.home_zone_id"}})
    rows = interactions(inter_csv)
    said = {str(r["name"]): r for r in indiv.coefficients.iter_rows(named=True)}  # cdap.csv is of both
    from_ = {}  # an interaction's coefficient -> its name in ActivitySim, and whether that is held (ties.py)
    for r in rows:
        name, number = r["coef"], re.fullmatch(r"[-+]?\d*\.?\d+(e[-+]?\d+)?", r["coef"], re.IGNORECASE)
        if number:  # a number (MWCOG) is a coefficient of its own, which is held
            name = "coef_" + name.replace("-", "neg").replace("+", "").replace(".", "_")
            coefs.values[name] = float(r["coef"])
        source = name, bool(number) or name in coefs.held
        if name in said and name in coefs and (said[name]["index"] or said[name]["value"] != coefs.value(name)):
            coefs.values[f"{name}_interaction"] = coefs.values[name]  # a term for some alternatives has the name
            name = f"{name}_interaction"
        r["coef"], from_[name] = name, source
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
    more_sources = ties.records((n, "", "", *from_.get(n, (n, n in coefs.held))) for n in more)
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
    folder.add("cdap_extra", _flag_reads(fixed_proportions(prop_csv, constants, names, kinds)))
    return indiv, len(rows), {"workers": persons.get("WORKER") or [], "children": persons.get("CHILD") or []}
