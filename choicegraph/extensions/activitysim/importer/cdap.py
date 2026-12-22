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

import re
from importlib import resources
from pathlib import Path

import polars as pl
import yaml

from . import spec as imp
from . import ties
from .configs import Configs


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
            raise imp.ImportError_(f"cdap interaction {kind!r} of {coef}")
    return out


def fixed_proportions(csv: Path, constants: dict, names: dict) -> dict:
    """FIXED_RELATIVE_PROPORTIONS_SPEC as a spec of log shares: a person's alternative is
    chosen in proportion to the row that its expression selects."""
    df = pl.read_csv(csv, infer_schema=False)
    alts = [c for c in df.columns if c not in ("Description", "Expression")]
    attributes, availability = {}, {}
    for alt in alts:
        terms = []
        for row in df.iter_rows(named=True):
            value = (row[alt] or "").strip()
            if value in ("", "0", "0.0"):
                continue
            cond = imp.ast.unparse(imp.translate(row["Expression"], constants, names, {}))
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
    text = resources.files("choicegraph.extensions.activitysim").joinpath("models.yaml").read_text()
    models = (yaml.safe_load(text) or {}).get("models") or yaml.safe_load(text)
    return {
        str(col)
        for entry in models.values()
        if isinstance(entry, dict) and isinstance(entry.get("as"), dict) and entry.get("choosers") == "persons"
        for col in entry["as"]
    }


def _flag_reads(text: str) -> str:
    """chooser.work_from_home as `chooser.work_from_home == True`: ActivitySim has False for a person the model did
    not choose for, and here the column is missing there (the way SANDAG's cdap specs read it)."""
    for col in sorted(_flags()):
        text = re.sub(rf"\bchooser\.{col}\b(?! ==)", f"(chooser.{col} == True)", text)
    return text


def import_cdap(
    yml: dict, cfgs: Configs, *, constants: dict, names: dict, folder: Path
) -> tuple[imp.Imported, int, list]:
    """Write cdap.yaml, cdap_indiv.yaml, cdap_extra.yaml and cdap.csv into `folder`.

    Returns the individual model's Imported (rows and skipped rows for the report), how many
    interaction rows there are, and the step's `with:`."""
    indiv_csv = cfgs.path(yml["INDIV_AND_HHSIZE1_SPEC"])
    coef_csv = cfgs.path(yml["COEFFICIENTS"])
    inter_csv = cfgs.path(
        yml.get("INTERACTION_COEFFICIENTS", "cdap_interaction_coefficients.csv")
    )  # ActivitySim's default name
    if indiv_csv is None or coef_csv is None or inter_csv is None:
        raise imp.ImportError_("cdap needs INDIV_AND_HHSIZE1_SPEC, COEFFICIENTS and INTERACTION_COEFFICIENTS files")
    coefs = imp.read_coefficients(coef_csv)
    indiv = imp.import_spec(
        indiv_csv,
        coefs,
        model="cdap_indiv",
        unit="persons",
        constants=constants,
        names=names,
        header="from ActivitySim's cdap_indiv_and_hhsize1.csv",
    )
    indiv.yaml["coefficients"] = "cdap.csv"
    if "orig." in imp.dump_yaml(indiv.yaml):  # zone columns of the person's home zone
        indiv.yaml = {k: v for k, v in indiv.yaml.items()}
        indiv.yaml = {
            **{k: indiv.yaml[k] for k in ("#", "model", "type", "unit") if k in indiv.yaml},
            "od": {"orig": "chooser.home_zone_id"},
            **{k: v for k, v in indiv.yaml.items() if k not in ("#", "model", "type", "unit")},
        }
    rows = interactions(inter_csv)
    numbered: set[str] = set()  # the coefficients named for a number: fixed
    for r in rows:  # a coefficient cell that is a number (MWCOG) is its own named coefficient
        if re.fullmatch(r"[-+]?\d*\.?\d+(e[-+]?\d+)?", r["coef"], re.IGNORECASE):
            name = "coef_" + r["coef"].replace("-", "neg").replace("+", "").replace(".", "_")
            coefs[name] = float(r["coef"])
            numbered.add(name)
            r["coef"] = name
    shared = pl.DataFrame(
        [{"name": r["coef"], "index": "", "value": float(coefs[r["coef"]])} for r in rows if r["coef"] in coefs]
        + [{"name": c, "index": "", "value": float(v)} for c, v in coefs.items() if c.startswith("coef_joint")],
        schema={"name": pl.String, "index": pl.String, "value": pl.Float64},
    ).unique(subset=["name"], keep="first", maintain_order=True)
    table = pl.concat(
        [indiv.coefficients, shared.filter(~pl.col("name").is_in(indiv.coefficients["name"].implode()))], how="diagonal"
    )
    table.write_csv(folder / "cdap.csv")
    held: frozenset[str] = getattr(coefs, "held", frozenset())
    indiv.coefficients = table  # the one file the spec and the interactions share
    indiv.sources = pl.concat(
        [
            indiv.sources,
            ties.records(
                (n, "", "", n, n in held or n in numbered)
                for n in shared["name"]
                if n not in set(indiv.sources["name"])
            ),
        ]
    )
    text = _flag_reads(imp.dump_yaml(indiv.yaml))
    if text.startswith("'# ': "):  # the importer's header key, as a plain comment
        text = "# " + text[len("'# ': ") :]
    (folder / "cdap_indiv.yaml").write_text(text)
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
    (folder / "cdap.yaml").write_text(imp.dump_yaml(members))
    prop_csv = cfgs.path(yml.get("FIXED_RELATIVE_PROPORTIONS_SPEC"))
    if prop_csv is not None:
        (folder / "cdap_extra.yaml").write_text(
            _flag_reads(imp.dump_yaml(fixed_proportions(prop_csv, constants, names)))
        )
    step_with = {"workers": persons.get("WORKER") or [], "children": persons.get("CHILD") or []}
    return indiv, len(rows), [step_with]
