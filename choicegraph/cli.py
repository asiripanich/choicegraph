"""The choicegraph command.

choicegraph graph   examples/urban                  # Mermaid text to stdout
choicegraph graph   examples/urban -o urban.html    # drawing, lint and Mermaid in one page
choicegraph graph   examples/urban -o urban.svg     # also .dot, .json, .mmd, .md
choicegraph lint    examples/urban
choicegraph run     examples/urban --out runs/base  # the run order in project.yaml
choicegraph run     examples/urban --packages travel --years 2025 --mode fractional --option segment_size=50
choicegraph explain runs/base firm_location --year 2031 --where chosen_zone=412
choicegraph explain runs/base tour_mode --year 2031 --shares
choicegraph coefficients examples/urban/packages/travel/models/auto_ownership.yaml asc
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
import time
from pathlib import Path

from .spec import SpecError


def _packages(text: str | None) -> list[str] | None:
    return [p.strip() for p in text.split(",") if p.strip()] if text else None


def _value(text: str):
    for cast in (int, float):
        try:
            return cast(text)
        except ValueError:
            pass
    return {"true": True, "false": False}.get(text.lower(), text)


def _pairs(items: list[str] | None, flag: str) -> dict:
    out = {}
    for item in items or []:
        k, sep, v = item.partition("=")
        if not sep or not k:
            raise SystemExit(f"{flag} {item!r}: write it as name=value")
        out[k] = _value(v)
    return out


def cmd_graph(args) -> int:
    from .core.graph import FORMATS, SUFFIX, describe, to_html, to_svg

    g = describe(args.project, _packages(args.packages))
    fmt = args.format or (SUFFIX.get(Path(args.out).suffix.lower()) if args.out else "mermaid")
    if fmt is None:
        raise SystemExit(f"cannot tell the format from {args.out!r}; pass --format ({', '.join(FORMATS)})")
    text = {"svg": to_svg, "html": to_html}[fmt](g, io=True) if args.io and fmt in ("svg", "html") else FORMATS[fmt](g)
    if args.out and Path(args.out).suffix.lower() == ".md":
        text = f"```mermaid\n{text}```\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(
            f"wrote {args.out} ({fmt}): {sum(n.kind == 'model' for n in g.nodes.values())} models, "
            f"{sum(n.kind == 'entity' for n in g.nodes.values())} entities",
            file=sys.stderr,
        )
    else:
        sys.stdout.write(text)
    if g.problems:
        print(f"{len(g.problems)} lint problems; run choicegraph lint {args.project}", file=sys.stderr)
    return 0


def cmd_lint(args) -> int:
    from .core.graph import describe

    g = describe(args.project, _packages(args.packages))
    n_models = sum(n.kind == "model" for n in g.nodes.values())
    if not g.problems:
        print(
            f"{g.name}: no problems in {len(g.packages)} packages and {n_models} models "
            f"(names and links checked; data is not loaded)"
        )
        return 0
    print(f"{g.name}: {len(g.problems)} problems")
    for p in g.problems:
        print(f"  - {p}")
    return 1


def cmd_run(args) -> int:
    from .core.project import Project, ProjectDecl
    from .data import DataError
    from .core.graph import describe

    problems = describe(args.project, _packages(args.packages)).problems
    if problems:
        print("lint found problems, so nothing was run:", *problems, sep="\n  - ")
        return 1
    t = time.perf_counter()
    # choices and reasons go to disk as each step logs them, so memory holds one step;
    # without --out they go to a folder that is deleted when the run ends
    scratch = None if args.out else tempfile.mkdtemp(prefix="choicegraph-log-")
    try:
        project = Project(
            ProjectDecl.load(args.project),
            _packages(args.packages),
            run_id=args.run_id,
            run_dir=args.out,
            **_pairs(args.option, "--option"),
        )
        project.log.stream_to(Path(args.out) / "log" if args.out else Path(str(scratch)))
        last = [None]

        def progress(year, package):
            if not args.quiet and year != last[0]:
                print(f"  {year}", end="", flush=True)
                last[0] = year

        print(f"running {project.decl.name} ({args.mode})", end="", flush=True)
        project.simulate(years=args.years, mode=args.mode, base=not args.no_base, progress=progress)
        print(f"\ndone in {time.perf_counter() - t:.1f} s: {project.log.count():,} choice rows")
        if args.out:
            project.save(args.out)
            print(f"saved the world and the choice log to {args.out}")
    except (SpecError, DataError, KeyError, ValueError) as exc:
        print(f"\nstopped: {exc}")
        return 1
    finally:
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)
    return 0


def cmd_explain(args) -> int:
    import polars as pl

    from .core.project import Project

    project = Project.load(args.run)
    filters = {"model": args.model, **_pairs(args.where, "--where")}
    if args.year is not None:
        filters["year"] = args.year
    models = project.log.models
    if filters["model"] not in models:
        print(f"{args.run} has no model {filters['model']!r}; its models: {', '.join(models)}", file=sys.stderr)
        return 1
    try:
        q = project.log.where(**filters)
    except (KeyError, ValueError, pl.exceptions.PolarsError) as exc:
        message = str(exc.args[0] if exc.args else exc).splitlines()[0]  # polars adds the query plan below
        print(f"cannot filter: {message}", file=sys.stderr)
        return 1
    if args.shares:
        with pl.Config(tbl_rows=-1):  # every option, however many
            print(q.shares())
        return 0
    print(q.explain(top=args.top))
    return 0


def cmd_coefficients(args) -> int:
    import polars as pl

    from .engine import compile_model
    from .spec import load_spec

    compiled = compile_model(load_spec(args.spec))
    names = args.names or sorted({n for n in compiled.coefficients["name"].to_list()})
    with pl.Config(tbl_rows=-1, tbl_cols=-1, tbl_hide_dataframe_shape=True, tbl_hide_column_data_types=True):
        for name in names:
            print(f"{name}:")
            print(compiled.coefficient_table(name))
    return 0


def build_parser() -> argparse.ArgumentParser:
    """The command line's parser, without running anything."""
    ap = argparse.ArgumentParser(prog="choicegraph", description="Declare, check, draw, run and explain choice models.")
    sub = ap.add_subparsers(dest="command", required=True)

    g = sub.add_parser("graph", help="draw the model system: entities, links, models, inputs and run order")
    g.add_argument("project", help="project folder (holds project.yaml)")
    g.add_argument(
        "-o",
        "--out",
        help="file to write; the format follows the extension "
        "(.html .svg .dot .json .mmd .md). Without it, Mermaid goes to stdout",
    )
    g.add_argument("--format", choices=["mermaid", "dot", "json", "svg", "html"])
    g.add_argument("--packages", help="comma-separated subset of packages")
    g.add_argument(
        "--io",
        action="store_true",
        help="in .svg and .html, also draw a line from each step to the entities it chooses, chooses from and writes",
    )
    g.set_defaults(fn=cmd_graph)

    lint = sub.add_parser("lint", help="check declarations, models, links and measures without loading data")
    lint.add_argument("project")
    lint.add_argument("--packages")
    lint.set_defaults(fn=cmd_lint)

    r = sub.add_parser("run", help="run the project in its run order")
    r.add_argument("project")
    r.add_argument("--years", help="2026-2040 or 2031; default: run.years in project.yaml")
    r.add_argument("--packages")
    r.add_argument("--mode", choices=["micro", "fractional"], default="micro")
    r.add_argument("--no-base", action="store_true", help="skip the base-year packages")
    r.add_argument("--option", action="append", help="data option, name=value (repeatable)")
    r.add_argument("--run-id", default="run")
    r.add_argument("--out", help="folder to save the world and the choice log in")
    r.add_argument("-q", "--quiet", action="store_true")
    r.set_defaults(fn=cmd_run)

    e = sub.add_parser("explain", help="why choosers chose what they chose, from a saved run")
    e.add_argument("run", help="folder written by choicegraph run --out")
    e.add_argument("model")
    e.add_argument("--year", type=int)
    e.add_argument("--where", action="append", help="filter, e.g. chosen_zone=412 or option=bus (repeatable)")
    e.add_argument("--top", type=int, default=2)
    e.add_argument("--shares", action="store_true", help="print shares by option instead")
    e.set_defaults(fn=cmd_explain)

    c = sub.add_parser(
        "coefficients", help="print a spec's coefficients: by key and alternative for p.name[..., alt] in all:"
    )
    c.add_argument("spec", help="a model's spec file; its coefficients: CSV is read")
    c.add_argument("names", nargs="*", help="parameters to show (default: all)")
    c.set_defaults(fn=cmd_coefficients)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # graph labels use arrows; Windows pipes default to cp1252
        if getattr(stream, "encoding", "utf-8").lower().replace("-", "") != "utf8" and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        return args.fn(args)
    except (SpecError, FileNotFoundError) as exc:
        print(f"choicegraph {args.command}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
