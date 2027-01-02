"""The commands that the Run form of the app stands for: what a person would type, in the order that they go.

One press of Start may ask for several things: the project as it is, scenarios of it, studies. Each is a command, the scenarios
one together:

    choicegraph run .                  the project as it is, first: the scenarios start from the road times and the shadow prices
                                       that it ends on, and what they change is read against it
    choicegraph run . --scenario a,b   as many at once as the memory and the cores allow (core.several_runs), one that another
                                       starts from (extends:) before it
    choicegraph study NAME             each by itself

So a run that is started here is the run that the command makes: checked in the same way before it starts, saved to the same
folder. `asked` works them out, and `plan` says of them what the form shows before anything starts: the commands, how many runs
they make, and which saved runs make way.

What the form sends (POST run):

    things       base, scenario/NAME, study/NAME (none: the project as it is)
    name         of one run that is asked for alone
    flow         one of run:, else the first
    sample, seed, seeds                          how much: which households, the seed, how many seeds each
    memory, workers, at_once, cores, checkpoint  the machine; checkpoint: all, or as the project says
    again        make every run again of a study that changed since its runs were made
    start        what scenarios start from: a saved run (--base), or :cold (--cold); empty: the run of the project as it is
    mode         fractional: shares in place of one choice for each person
    options      {name: value} of the project's own options, for these runs alone; an empty value: as the project says
    from, name, memory, workers, cores, checkpoint    `choicegraph run --from` instead: the saved run to carry on from (continue_run.py)
    calibration, name, sample, passes, cores, options, resume    `choicegraph calibrate` instead
    find         `choicegraph find` instead: {what, low, high, until, value, is, within, runs, again}
    split        {run, base, again}: `choicegraph compare RUN --parts` instead, asked for in Results
    tries        {estimation, specification}, sample: the project with a specification of an estimation that was fitted, which
                 changes nothing in it; the project as it is goes first when it has no run to compare with
"""

from __future__ import annotations

import itertools
import re
import shlex
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from ..core.saved import runs, seeds, warm_start
from ..core.settings import options as project_options, scenarios, studies
from ..core.settings.project_settings import ProjectDecl
from ..core.settings.save import AUTO
from ..core.start_run import parse_workers
from ..core.world.run_tables import parse_sample
from ..errors import ChoicegraphError, SpecError
from ..machine import cores
from ..machine.memory import parse_memory
from .continue_run import kept_places
from .settings import text_of
from .without_commands import in_app

BASE = "base"  # the project as it is
COLD = ":cold"  # of `start`: afresh, as the project's own run did
ONE_PROCESS = "the no-install version has one process: {}. Once installed, choicegraph does all of these"
NAME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-")


@dataclass(frozen=True)
class Command:
    """One command, and the runs that it makes."""

    argv: tuple[str, ...]  # what follows `choicegraph`
    makes: dict[str, str]  # the names in runs/ that it saves to -> what each one is: base, scenario/NAME, study/NAME;
    # calibration/NAME; or of a batch its kind and what it is of: KIND/NAME of the run that it stands beside
    typed: str  # as a person types it in the project's folder
    count: int = 1  # the runs that it makes, with every seed and every draw
    way: tuple[str, ...] = ()  # the saved runs that make way for them
    # of scenarios: the name of each one's run -> those of the runs that it can stand beside, the nearest first, which it starts from
    bases: dict[str, list[str]] = field(default_factory=dict)
    lone: dict[str, str] = field(
        default_factory=dict
    )  # and of those that start from a scenario without a run: that one
    kept: int = 0  # of a study: its runs that are there, and stay
    changed: str = ""  # why a study can't carry on from the runs that are there; empty when it can
    again: bool = False  # and that it makes them all again
    flow: str = ""  # of a run that is carried on: the flow that it ran


def free_name(root: Path, usual: str = runs.DEFAULT_NAME) -> str:
    """The name of a run that is given none: its usual one, or run-2, run-3 ... once a run has that (dearer-2 for a scenario)."""
    stem = "run" if usual == runs.DEFAULT_NAME else usual
    names = itertools.chain([usual], (f"{stem}-{n}" for n in itertools.count(2)))
    return next(n for n in names if not runs.run_folder(root, n).exists())


# ---------------------------------------------------------------------------- what the boxes of the form hold
def _text(args: dict, key: str) -> str:
    return str(args.get(key) or "").strip()


def _value(args: dict, key: str) -> str:
    """The text of a box, which is one value of a command: no flag, and nothing beside it."""
    text = _text(args, key)
    if text.startswith("-") or any(c.isspace() for c in text):
        raise SpecError(f"{text!r} is not a value")
    return text


def _whole(args: dict, key: str, what: str, least: int) -> str:
    text = _text(args, key)
    if text and not (text.isascii() and text.isdecimal() and int(text) >= least):
        raise SpecError(f"{what}: a whole number, {least} or more, not {text!r}")
    return text


def _sample(args: dict) -> str:
    """Which households: 1000, 10%, all, [12,15], or a file of their ids."""
    text = "".join(_text(args, "sample").split())
    if text and not text.endswith((".csv", ".parquet")):
        _reads(
            lambda: parse_sample(text, ""),
            "Households",
            "a number, a share such as 10%, ids such as [12, 15], or all",
            text,
        )
    return text


def _machine(args: dict) -> dict[str, str]:
    """What the machine gives a run, by its flags."""
    memory, workers = _text(args, "memory").replace(" ", ""), _text(args, "workers")
    _reads(lambda: parse_memory(memory or None, ""), "Memory", "GB such as 8, or a share such as 80%", memory)
    _reads(lambda: parse_workers(workers or None), "Blocks at once", "a whole number, 1 or more, or auto", workers)
    return {"--memory": memory, "--workers": workers, "--cores": _whole(args, "cores", "Processor cores", 1)}


def _reads(check: Callable[[], object], what: str, takes: str, text: str) -> None:
    try:
        check()
    except ChoicegraphError:
        raise SpecError(f"{what}: {takes}, not {text!r}") from None


def _name(text: str) -> str:
    if not set(text) <= NAME_CHARS or text[0] in ".-":
        raise SpecError(f"{text!r} is not a run name: letters, digits, _ . and -, not starting with . or -")
    return text


def _flags(given: dict[str, str]) -> list[str]:
    return [word for flag, value in given.items() if value for word in (flag, value)]


def _options(root: Path, args: dict, decl: ProjectDecl | None = None) -> dict[str, str]:
    """The project's own options that are given a value for these runs."""
    given = {str(name): str(value).strip() for name, value in (args.get("options") or {}).items()}
    given = {name: value for name, value in given.items() if value}
    if not given:
        return {}
    own = own_options(decl or ProjectDecl.load(root))
    for name, value in given.items():
        if name not in own:
            raise SpecError(f"{name}: the project has no such option; it has {', '.join(own) or 'none'}")
        if "\n" in value:
            raise SpecError(f"{name}: one value, on one line")
    return given


def own_options(decl: ProjectDecl) -> dict[str, object]:
    """The options that the project's own code and its inputs: read, with their values; None for one that has none."""
    names = [*decl.options, *sorted((project_options.taken(decl) or set()) - set(decl.options))]
    return {str(n): decl.options.get(n) for n in names if n not in project_options.RUN_OPTIONS}


def _given(options: dict[str, str]) -> list[str]:
    return [word for name, value in options.items() for word in ("--option", f"{name}={value}")]


def _typed(words: Iterable[str]) -> str:
    return shlex.join(["choicegraph", *words])


# ---------------------------------------------------------------------------- the commands
def asked(root: Path, args: dict, several: bool = True) -> list[Command]:
    """The commands of what the form was given, in the order that they go. several: whether there may be processes side by side;
    a browser tab has one, so there each scenario is a command of its own, and its seeds go one after the other
    (scripts/ui_tab/app_in_tab.py)."""
    if _text(args, "calibration"):
        return [_calibration(root, args)]
    if args.get("find"):
        return [_find(root, args["find"], several)]
    if args.get("split"):
        return [_split(root, dict(args["split"]), several)]
    if args.get("tries"):
        return _tried(root, args)
    if _text(args, "from"):
        return [_carried_on(root, args, several)]
    things = [BASE] if args.get("things") is None else list(dict.fromkeys(args["things"]))
    if not things:
        raise SpecError("Tick what to run")
    flow = _text(args, "flow") or None
    decl = ProjectDecl.load(root, flow=flow)
    if flow == next(iter(decl.flows), None):  # which the command runs without being told
        flow = None
    of: dict[str, list[str]] = {"scenario": [], "study": []}
    for thing in things:
        kind, _, name = thing.partition("/")
        if thing != BASE:
            of.get(kind, []).append(name)
            if kind not in of or not name or name.startswith("-"):
                raise SpecError(f"{thing!r} is nothing that can be run")
            if kind == "scenario" and scenarios.is_path(name):  # which --scenario takes, for a file of any folder
                raise SpecError(f"{name} is a file: name a scenario of the project, such as 2050")
    alone = len(things) == 1 and not of["study"]
    seeds = int(_whole(args, "seeds", "Runs with other seeds", 1) or 1)
    at_once = _whole(args, "at_once", "Runs at once", 1)
    machine = _machine(args)
    whole = _text(args, "checkpoint") == "all"
    if not several and (of["study"] or at_once or any(machine.values())):
        raise SpecError(ONE_PROCESS.format("one run at a time, no study, and nothing to say of the machine"))
    mode, own = _text(args, "mode"), _options(root, args, decl)
    names = {
        thing: _name(str(n)) for thing, n in (args.get("names") or {}).items()
    }  # what each is saved to, where said
    if mode not in ("", "micro", "fractional"):
        raise SpecError(f"Choices: micro or fractional, not {mode!r}")
    start = _value(args, "start") if of["scenario"] else ""
    if start and start not in (COLD, names.get(BASE)) and not finished(runs.run_folder(root, _name(start))):
        raise SpecError(f"Scenarios start from: runs/{start} is no run that finished")
    much = {"--sample": _sample(args), "--seed": _whole(args, "seed", "Random seed", 0)}
    if seeds > 1:
        much["--seeds"] = str(seeds)

    def run(these: dict[str, str]) -> Command:
        """The command that runs these: {the name of a run: what it is}."""
        named = [thing.partition("/")[2] for thing in these.values() if thing != BASE]
        flags = {
            "--flow": flow or "",
            "--scenario": ",".join(named),
            "--base": start if named and start != COLD else "",
            "--mode": mode if mode == "fractional" else "",
            "--name": next((n for n, thing in these.items() if len(these) == 1 and n != usuals[thing]), ""),
            **much,
            "--memory": machine["--memory"],
            "--workers": machine["--workers"],
            "--at-once": at_once if seeds > 1 or len(named) > 1 else "",
            "--cores": machine["--cores"],
            "--checkpoint": "all" if whole else "",
        }
        way = tuple(n for n in these if runs.run_folder(root, n).exists())
        words = [*_flags(flags), *(["--cold"] if named and start == COLD else []), *_given(own)]
        its = {n: read[each] for n, each in these.items() if each in read}
        if named and start not in ("", COLD):  # the run that all of them start from
            bases, lone = {n: [start] for n in its}, {}
        else:
            bases = {n: _read_against(root, one, set(saves.values()) - {n}) for n, one in its.items()}
            lone = {
                n: _above(one)[0] for n, one in its.items() if _above(one) and bases[n][0] != warm_start.bases(one)[0]
            }
        typed, argv = _typed(["run", ".", *words]), ("run", str(root), *words)
        return Command(argv, these, typed, count=len(these) * seeds, way=way, bases=bases, lone=lone)

    # the project with each scenario; one that another starts from goes before it
    read = {f"scenario/{each}": ProjectDecl.load(root, flow=flow, scenario=each) for each in of["scenario"]}
    read = dict(sorted(read.items(), key=lambda it: len(warm_start.bases(it[1]))))
    saves = {}  # what each one is -> its usual name
    if BASE in things:
        saves[BASE] = runs.default_name(decl)
    for thing, one in read.items():
        saves[thing] = runs.saved_as(one, _text(args, "name") or None if alone else None)
    usuals = dict(saves)  # the names that a run has unless it is told another
    if alone:
        (thing,) = things
        usual = runs.default_name(read.get(thing, decl))
        saves = {thing: _name(_text(args, "name") or free_name(root, usual))}
        usuals = {thing: usual}
    saves |= {thing: n for thing, n in names.items() if thing in saves}
    named = {n: thing for thing, n in saves.items() if thing != BASE}
    out = [run({saves[BASE]: BASE})] if BASE in saves else []
    if named:
        out += [run(named)] if several else [run({n: thing}) for n, thing in named.items()]
    return out + [_study(root, decl, each, flow, args, much, machine, at_once, own) for each in of["study"]]


def _read_against(root: Path, decl: ProjectDecl, made: set[str]) -> list[str]:
    """The names of the runs that a scenario's run can stand beside, the nearest first: those that have finished or that go before it
    (made), else the project's own."""
    names = warm_start.bases(decl)
    return [n for n in names if n in made or finished(runs.run_folder(root, n))] or names[-1:]


def _above(decl: ProjectDecl) -> list[str]:
    """The scenarios that the project's scenario starts from, the nearest first."""
    return [] if decl.scenario is None else decl.scenario.below


def _study(
    root: Path,
    decl: ProjectDecl,
    name: str,
    flow: str | None,
    args: dict,
    much: dict,
    machine: dict,
    at_once: str,
    own: dict[str, str],
) -> Command:
    """`choicegraph study`, which draws the seeds of its runs itself and shares the machine out among them."""
    from ..core.start_run import option_pairs
    from ..core.study import standing
    from ..core.study_plan import Plan

    given = option_pairs([f"{k}={v}" for k, v in {"sample": much["--sample"], **own}.items() if v], "Households")
    plan = Plan.of(str(root), name, flow, given, None, make_skims=False)
    have, changed = standing(plan)
    again, kept = bool(changed and args.get("again")), 0 if changed else have
    flags = {"--flow": flow or "", "--sample": much["--sample"], "--memory": machine["--memory"], "--at-once": at_once}
    words = [*_flags({**flags, "--cores": machine["--cores"]}), *_given(own), *(["--again"] if again else [])]
    return Command(
        ("study", name, str(root), *words),
        {plan.folder.name: f"study/{name}"},
        _typed(["study", name, *words]),
        count=len(plan.runs) - kept,
        way=(plan.folder.name,) if again else (),
        kept=kept,
        changed="; ".join(changed),
        again=again,
    )


def _carried_on(root: Path, args: dict, several: bool) -> Command:
    """`choicegraph run --from`, which takes the scenario, the flow, the households and the seed from the saved run."""
    source = _name(_value(args, "from"))
    folder = runs.run_folder(root, source)
    if not runs.is_run(folder) or not kept_places(folder):
        raise SpecError(f"{source} is no saved run that kept checkpoints")
    usual = re.sub(r"-\d+$", "", source)  # of run-2 and dearer-2: run and dearer, which free_name counts on from
    name = _name(_text(args, "name") or free_name(root, runs.DEFAULT_NAME if usual == "run" else usual))
    if name == source:
        raise SpecError(f"The run that it carries on from stays as it is: give the new one another name than {source}")
    machine = _machine(args)
    if any(machine.values()) and not several:
        raise SpecError("the no-install version has one process, so there is nothing to say of the machine")
    flags = {"--name": name, **machine, "--checkpoint": "all" if _text(args, "checkpoint") == "all" else ""}
    short = folder.relative_to(root).as_posix() if folder.is_relative_to(root) else str(folder)
    return Command(
        ("run", "--from", str(folder), *_flags(flags)),
        {name: f"from/{source}"},
        _typed(["run", "--from", short, *_flags(flags)]),
        way=(name,) if runs.run_folder(root, name).exists() else (),
        flow=runs.read(folder).get("flow") or "",
    )


def _calibration(root: Path, args: dict) -> Command:
    """`choicegraph calibrate`, which saves to the calibration's own name unless it is given another."""
    calibration = _value(args, "calibration")
    name = _name(_text(args, "name") or calibration)
    flags = {
        "--name": name if name != calibration else "",
        "--sample": _sample(args),
        "--passes": _whole(args, "passes", "Passes", 1),
        "--cores": _whole(args, "cores", "Processor cores", 1),
    }
    if args.get("resume"):  # one that carries on keeps the options it had
        flags["--sample"] = ""
    own = {} if args.get("resume") else _options(root, args)
    words = [*(["--resume"] if args.get("resume") else []), *_flags(flags), *_given(own)]
    way = (name,) if runs.run_folder(root, name).exists() else ()
    return Command(
        ("calibrate", calibration, str(root), *words),
        {name: f"calibration/{calibration}"},
        _typed(["calibrate", calibration, *words]),
        way=way,
    )


def _find(root: Path, args: dict, several: bool) -> Command:
    """`choicegraph find`: its runs go into one folder, and those that are there are used again."""
    from ..core import find, find_ask

    if not several:
        raise SpecError(ONE_PROCESS.format("no search"))
    decl = ProjectDecl.load(root)
    knob = find_ask.knob(decl, _text(args, "what"), find.skims_of(decl))
    low, high = _text(args, "low"), _text(args, "high")
    find.limits(knob, (low, high))
    find_ask.split_watched(_text(args, "until"))
    value, goal, within = _text(args, "value"), _text(args, "is"), _text(args, "within")
    wanted = find_ask.wanted(goal, value or "count")
    if within:
        wanted.within(within, 1.0, 1.0)
    most = _whole(args, "runs", "Runs at most", 3)
    flags = {"--value": value, "--within": within, "--runs": most}
    asked_for = ["--between", low, high, "--until", _text(args, "until"), "--is", goal]
    words = [*asked_for, *_flags(flags), *(["--again"] if args.get("again") else [])]
    name = find.usual_name(knob)
    return Command(
        ("find", knob.id, str(root), *words),
        {name: f"find/{knob.id}"},
        _typed(["find", knob.id, *words]),
        again=bool(args.get("again")),
        count=int(most or find.find_search.MOST),
    )


def _split(root: Path, args: dict, several: bool) -> Command:
    """`choicegraph compare RUN --parts`, which makes the runs that tell the changes of its scenario apart."""
    from ..core.change_by_part import KIND, Split

    if not several:
        raise SpecError(ONE_PROCESS.format("no runs that tell changes apart"))
    run, base = _value(args, "run"), _value(args, "base")
    meta = runs.read(runs.run_folder(root, run))
    if not meta.get("scenario"):
        raise SpecError(f"{run} is a run of no scenario")
    split = Split.of(root, meta["scenario"], meta.get("flow"))
    if split.parts.wrong:
        raise SpecError(split.parts.wrong)
    there, changed = split.standing(runs.run_folder(root, base))
    kept = 0 if changed or args.get("again") else sum(folder is not None for folder in there.values())
    words = ["--parts", "--base", base, *(["--again"] if changed or args.get("again") else [])]
    return Command(
        ("compare", run, str(root), *words),
        {split.name: f"{KIND}/{split.parts.scenario.name}"},
        _typed(["compare", run, *words]),
        count=len(there) - kept,
        kept=kept,
        changed=changed,
        again="--again" in words,
    )


def tried_as(estimation: str, specification: str) -> str:
    """What the run is called in which a specification of an estimation is tried: as the scenario beside its results."""
    return f"{estimation}_{specification}"


def _tried(root: Path, args: dict) -> list[Command]:
    """`choicegraph run --scenario` with the scenario that the fit of a specification left beside its results."""
    from ..core.estimation import save_to_project

    name, one = (_value(args["tries"], key) for key in ("estimation", "specification"))
    file = save_to_project.try_out(save_to_project.fit_of(root, name, one))
    decl = ProjectDecl.load(root, scenario=file)
    run, base = _name(runs.saved_as(decl, None)), warm_start.bases(decl)[0]
    words = _flags({"--sample": _sample(args)})
    short = file.relative_to(root).as_posix() if file.is_relative_to(root) else str(file)
    way = (run,) if runs.run_folder(root, run).exists() else ()
    its = Command(
        ("run", str(root), "--scenario", str(file), *words),
        {run: f"scenario/{run}"},
        _typed(["run", ".", "--scenario", short, *words]),
        way=way,
        bases={run: [base]},
    )
    if finished(runs.run_folder(root, base)):
        return [its]
    way = (base,) if runs.run_folder(root, base).exists() else ()
    return [Command(("run", str(root), *words), {base: BASE}, _typed(["run", ".", *words]), way=way), its]


# ---------------------------------------------------------------------------- what the form shows
def plan(root: Path, args: dict, several: bool = True) -> dict:
    """What Start would do with the form as it stands: {commands, runs: how many, saves: {what: its name in runs/}, way: the saved
    runs that make way, free: a name that no run has, no_base: whether a scenario has no run to be read against, neither of the
    project as it is nor of a scenario that it starts from, lone: {the run of a scenario: the one that it starts from, which has no
    run}, studies: {name: {runs, kept, changed}}}."""
    commands = asked(root, args, several)
    saves = {thing: name for c in commands for name, thing in c.makes.items()}
    lacks = {names[0] for c in commands for names in c.bases.values()} - set(saves.values())
    return {
        "commands": [c.typed for c in commands],
        "runs": sum(c.count for c in commands),
        "saves": saves,
        "way": [name for c in commands for name in c.way],
        "free": free_name(root),
        "no_base": any(not finished(runs.run_folder(root, base)) for base in lacks),
        "lone": {name: scenario for c in commands for name, scenario in c.lone.items()},
        "studies": {
            thing.partition("/")[2]: {"runs": c.count + c.kept, "kept": c.kept, "changed": c.changed}
            for c in commands
            for thing in c.makes.values()
            if thing.startswith("study/")
        },
    }


def finished(folder: Path) -> bool:
    for marker in ("run.json", seeds.FILE):
        try:
            return runs.said(folder / marker).get("status") == "finished"
        except (OSError, ValueError):
            continue
    return False


def holds(decl: ProjectDecl) -> dict:
    """What a run has where the form is empty, as its boxes say it in grey."""
    return {
        "sample": str(decl.options.get("sample") or "all"),
        "seed": str(decl.seed),
        "memory": "automatic" if decl.memory_gb is None else f"{decl.memory_gb:g} GB",
        "cores": str(decl.cores or f"all {cores.machine()}"),
        "checkpoint": "auto" if (every := decl.save.checkpoints).steps == AUTO else "set" if every.on else "",
        "base": warm_start.bases(decl)[-1],
        "options": {name: text_of(value) for name, value in own_options(decl).items()},
    }


def things(decl: ProjectDecl) -> list[dict]:
    """What can be ticked: {id, name, says, draws, below: of a scenario that starts from another}, the project as it is first. says: how its file describes it, or why the file
    does not read (wrong)."""
    out: list[dict] = [{"id": BASE, "name": "", "says": "", "wrong": "", "draws": None}]
    for name in scenarios.names(decl.chain):
        out.append({"id": f"scenario/{name}", "name": name, "draws": None, **_described(scenarios.read, decl, name)})
    for name in studies.names(decl.chain):
        said = _described(studies.read, decl, name)
        out.append({"id": f"study/{name}", "name": name, "draws": said.pop("runs", None), **said})
    return out


def _described(read, decl: ProjectDecl, name: str) -> dict:
    try:
        found = read(decl.chain, name)
    except (ChoicegraphError, OSError) as exc:
        return {"says": "", "wrong": in_app(str(exc))}
    more = {"runs": found.runs} if isinstance(found, studies.Study) else {"below": bool(found.below)}
    return {"says": found.description or "", "wrong": "", **more}
