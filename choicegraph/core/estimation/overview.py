"""An estimation with all its specifications: how far each is, what each found, and two of them number by number.

`choicegraph estimate NAME --compare` prints it, and the app's page of an estimation shows it.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import cache, partial
from pathlib import Path

import polars as pl

from ...errors import ChoicegraphError, SpecError
from ..project import Project
from ..reporting.colour import mark
from ..settings.project_settings import ProjectDecl
from . import compare_specifications, estimation_file, save_to_project, specifications
from .compare_specifications import Compared, Side
from .specifications import PROJECT

ESTIMATES = "estimates.csv"
MOST = 15  # coefficients of two that are printed


@dataclass(frozen=True)
class Listed:
    """One way that an estimation writes its models."""

    name: str  # PROJECT for the project's own
    description: str | None
    state: str  # save_to_project.NONE, UNSETTLED, CHANGED or FITTED
    side: Side | None  # over all the models that it fitted
    held: int
    choices: int
    in_project: bool  # the project's model is this one, with the values that its fit found
    folder: Path  # of its results
    same_choices: bool = True  # as the first that is listed with a fit
    error: str | None = None  # why it can't be read
    before: float | None = None  # the log-likelihood of the same choices with the values that it started from

    @property
    def specification(self) -> str | None:
        return None if self.name == PROJECT else self.name


def listing(
    root: str | Path, name: str, known: Callable[[str, Callable[[], Listed]], Listed] | None = None
) -> list[Listed]:
    """The project's own model and the specifications of an estimation. The project's own is left out when it is one of the
    others, with the values that its fit found. known(name, look): gives what was seen before of a specification whose files
    are the same since, or looks, as each one reads the project again."""
    decl = ProjectDecl.load(root)
    est = estimation_file.read(decl.chain, name)
    known = known or (lambda _, look: look())
    project = cache(lambda: Project(decl, build=False))

    def specification(one: str) -> Listed:
        folder, error, said, state = estimation_file.results(root, name, one), None, None, save_to_project.NONE
        try:
            spec = specifications.read(est, one)
            said = spec.description
            state = save_to_project.state(Project(spec.over(decl), build=False), folder)
        except (ChoicegraphError, OSError, KeyError, ValueError) as exc:
            error = str(exc)
        return _one(one, said, state, folder, save_to_project.holds(project(), folder), error)

    def own() -> Listed:
        folder = estimation_file.results(root, name)
        return _one(PROJECT, est.description, save_to_project.state(project(), folder), folder, True, None)

    out = [known(one, partial(specification, one)) for one in specifications.names(est)]
    if not any(x.in_project for x in out):
        out.insert(0, known(PROJECT, own))
    first = next((x for x in out if x.side is not None), None)
    told = None if first is None else (save_to_project.about(first.folder) or {})["choices"]
    return [
        x
        if x.side is None or told is None or (save_to_project.about(x.folder) or {})["choices"] == told
        else replace(x, same_choices=False)
        for x in out
    ]


def _one(name: str, said: str | None, state: str, folder: Path, here: bool, error: str | None) -> Listed:
    about = save_to_project.about(folder)
    if about is None:
        return Listed(name, said, state, None, 0, 0, here, folder, error=error)
    done = [f for f in about["fits"] if f["not_fitted"] is None]
    held, choices = sum(f["held"] for f in done), sum(f["choosers"] for f in done)
    side = None
    if state != save_to_project.UNSETTLED and done:
        sides = [compare_specifications.side_of(f) for f in done]
        equal = sum(f["log_likelihood"]["equal_shares"] for f in done)
        end = sum(s.log_likelihood for s in sides)
        bics = [s.bic for s in sides if s.bic is not None]
        bic = sum(bics) if len(bics) == len(sides) else None
        side = Side(end, sum(s.fitted for s in sides), bic, 1 - end / equal if equal else 0.0)
    before = sum(f["log_likelihood"]["now"] for f in done) if side else None
    return Listed(name, said, state, side, held, choices, here, folder, error=error, before=before)


def of(listed: Sequence[Listed], name: str) -> Listed:
    """The one that is called `name`, whose fit can be compared. The project is the one that it has as its model."""
    found = next((x for x in listed if x.name == name), None)
    if found is None and name == PROJECT:
        found = next((x for x in listed if x.in_project), None)
    if found is None:
        raise SpecError(f"there is no specification {name}; there are {', '.join(x.name for x in listed)}")
    if found.side is None:
        why = "did not settle" if found.state == save_to_project.UNSETTLED else "has not been fitted"
        raise SpecError(f"{name} {why}, so there is nothing to compare")
    return found


def beside(first: Listed, second: Listed) -> list[Compared]:
    """How two of them compare, kept beside the results until one is fitted again."""
    runs = next(p for p in first.folder.parents if p.name not in (specifications.FOLDER,))
    return compare_specifications.saved(first.folder, second.folder, runs / "compared")


def apart(compared: Sequence[Compared]) -> list[Compared]:
    """Those of the comparisons of two that have something to tell: the models that both write in the same way, as a
    specification of one model leaves the others, are left out where there are others."""
    return [c for c in compared if c.test != compare_specifications.SAME] or list(compared[:1])


def numbers(first: Listed, second: Listed) -> pl.DataFrame:
    """The coefficients of two fits beside each other, of the models that they write otherwise: coefficient, model, and
    value, error, whether it was fitted and why not of each (first_value, ...), null for one that has no such coefficient."""
    models = [m for c in apart(beside(first, second)) for m in c.models]
    parts = []
    for side, one in (("first", first), ("second", second)):
        table = pl.read_csv(
            one.folder / ESTIMATES, schema_overrides={"standard_error": pl.Float64, "value": pl.Float64}
        )
        parts.append(
            table.filter(pl.col("model").is_in(models)).select(
                "model",
                "coefficient",
                pl.col("value").alias(f"{side}_value"),
                pl.col("standard_error").alias(f"{side}_error"),
                (pl.col("status") == "fitted").alias(f"{side}_fitted"),
                pl.col("before").alias(f"{side}_before"),
                pl.col("why").cast(pl.String).alias(f"{side}_why"),
            )
        )
    both = parts[0].join(parts[1], on=["model", "coefficient"], how="full", coalesce=True, maintain_order="left_right")
    return both


# ---------------------------------------------------------------- for the console
_STATES = {
    save_to_project.NONE: "not fitted yet",
    save_to_project.UNSETTLED: "did not settle",
    save_to_project.CHANGED: "changed since it was fitted",
}


def lines(listed: Sequence[Listed]) -> list[str]:
    """The specifications in a table, each beside the project's own model."""
    head = ("", "fitted", "log-likelihood", "BIC", "")
    rows = [head]
    for x in listed:
        s, name = x.side, "the project's model" if x.name == PROJECT else x.name
        note = [x.error or _STATES.get(x.state, "")]
        note += ["in the project"] * (x.in_project and x.name != PROJECT)
        note += ["fitted to other choices"] * (not x.same_choices)
        rows.append(
            (
                name,
                "" if s is None else f"{s.fitted}",
                "" if s is None else f"{s.log_likelihood:,.1f}",
                "" if s is None or s.bic is None else f"{s.bic:,.1f}",
                "; ".join(n for n in note if n),
            )
        )
    wide = [max(len(r[i]) for r in rows) for i in range(4)]
    out = [
        f"  {r[0]:<{wide[0]}}  {r[1]:>{wide[1]}}  {r[2]:>{wide[2]}}  {r[3]:>{wide[3]}}  {r[4]}".rstrip() for r in rows
    ]
    return [mark("quiet", out[0]), *out[1:]]


def pair_lines(first: Listed, second: Listed) -> list[str]:
    """Two of them: which fits better, and their coefficients beside each other."""
    names = ["the project's model" if x.name == PROJECT else x.name for x in (first, second)]
    out = [c.said(*names) for c in beside(first, second)]
    table = by_difference(numbers(first, second))
    fitted, table = len(table), table.head(MOST)
    if table.is_empty():
        return out
    if table["model"].n_unique() > 1:
        table = table.with_columns(coefficient=pl.concat_str("model", pl.lit(": "), "coefficient"))
    most = f"the {MOST} that differ most, of {fitted}" if fitted > MOST else "value"
    most += " (standard error)"
    wide = max(len(n) for n in [most, *table["coefficient"]])
    out += ["", mark("quiet", f"  {most:<{wide}}  {names[0]:>20}  {names[1]:>20}")]
    for r in table.iter_rows(named=True):
        each = [_shown(r[f"{s}_value"], r[f"{s}_error"], r[f"{s}_fitted"], r[f"{s}_why"]) for s in ("first", "second")]
        out.append(f"  {r['coefficient']:<{wide}}  {each[0]:>20}  {each[1]:>20}")
    if fitted > MOST:
        out += ["", f"All of them: {second.folder / ESTIMATES}"]
    return out


def by_difference(table: pl.DataFrame) -> pl.DataFrame:
    """The coefficients that only one of the two has, then the others that one of them fitted, by how many standard errors
    they are apart."""
    fitted = pl.any_horizontal(pl.col("first_fitted", "second_fitted").fill_null(False))
    alone = pl.any_horizontal(pl.col("first_fitted", "second_fitted").is_null())
    gap = (pl.col("first_value") - pl.col("second_value")).abs() / pl.max_horizontal("first_error", "second_error")
    return (
        table.filter(fitted | alone)
        .with_columns(alone=alone, gap=gap.fill_nan(None).fill_null(0.0))
        .sort("alone", "gap", descending=True, maintain_order=True)
        .drop("alone", "gap")
    )


def _shown(value: float | None, error: float | None, fitted: bool | None, why: str | None) -> str:
    if fitted is None:
        return "-"
    if value is None:
        return "held"
    if not fitted:
        return f"{value:.4g} held" + (f": {why}" if why else "")
    return f"{value:.4g}" + (f" ({error:.2g})" if error else "")
