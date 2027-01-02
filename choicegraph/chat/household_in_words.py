"""The simulated household that is open in Explain, in words for an AI chat, where project.yaml shares it
(`ai_chat: {share_simulated: true}`, core.settings.ai_chat).

It is the one on the screen and no other: the chat can't ask for a household by itself. A project that another one uses as its
survey holds people who answered, so nothing is told there whatever its project.yaml says (`shared`), and only
`share_surveys:` tells of those.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.settings import ai_chat, validation
from ..core.settings.project_settings import ProjectDecl
from ..errors import ChoicegraphError, SpecError
from ..ui.household_day import clock

if TYPE_CHECKING:
    from ..ui.households import Households

OPTIONS = 12  # of one choice that are told, the likeliest first
SMALL = {
    *"a an and at by did do does for from go goes going he her his household in is it of on or person she the their them they to was went why with".split()
}
PARTS = 8  # of the utility of an option, those that weigh most


def told(households: "Households", run: str, home: Mapping, choice: str, number: int, brief: bool = False) -> str:
    """home: as Households.household has it. choice: the one that is open on the page, by its id; number: another one, by its place in the list of this answer.
    brief: for one that the chat has just opened: who they are and their trips, or the one choice and why."""
    key, chosen = home["id"], home["choices"]
    picked = picked_of(home, choice, number)
    places = home["places"]
    out = [
        f"The household on the screen, number {key} of the run {run}, one of {home['of']:,} simulated ones: {home['title']}"
    ]
    if brief and picked is not None:
        who = [
            f"{p['name']}{f' ({about})' if (about := p['about']) else ''}"
            for p in home["people"]
            if p["n"] in picked["who"]
        ]
        return "\n".join([*out, *who, "", *_why(picked, households.choice(run, key, picked["id"])), *home["notes"]])
    out += _facts(home["facts"])
    trips = {trip["id"]: trip for trip in home["trips"]}
    for person in home["people"]:
        about = f" ({person['about']})" if person["about"] else ""
        out += ["", f"Person {person['n']}: {person['name']}{about}", *_facts(person["facts"])]
        out += [_trip(trips[t], places) for t in person["trips"] if t in trips] or ["- makes no trips"]
    if brief:
        return "\n".join([*out, *home["notes"]])
    out += ["", "What the model chose for them, in the order of the run (probability of what was chosen):"]
    out += [f"{n}. {_choice(c)}" for n, c in enumerate(chosen, 1)]
    if picked is not None:
        out += ["", *_why(picked, households.choice(run, key, picked["id"]))]
    else:
        out += ["", "Ask again with the number of a choice for why it came out so."]
    return "\n".join([*out, *home["notes"]])


def meant(home: Mapping, asked: str, person: int = 0) -> list[Mapping]:
    """The choices of a household that a person means by words such as `work at Main Beach`: those with most of the words in what was
    chosen, for what and by whom, a rare word before one that many have. person: whose day is open, who goes first."""
    words = {w for w in _words(asked) if w not in SMALL}
    names = {p["n"]: f"person {p['n']} {p['name']} {p['about']}" for p in home["people"]}
    have = [
        set(_words(" ".join([c["model"], c["title"], c["took"], *(names.get(n, "") for n in c["who"])])))
        for c in home["choices"]
    ]
    fits = [{w for w in words if any(_same(w, h) for h in its)} for its in have]
    rare = {w: 1 / sum(w in f for f in fits) for w in set().union(*fits)} if fits else {}
    worth = [
        round(sum(rare[w] for w in f) + (0.001 if person in c["who"] else 0), 6) for f, c in zip(fits, home["choices"])
    ]
    most = max(worth, default=0)
    return [c for c, its in zip(home["choices"], worth) if its == most] if most >= 0.01 else []


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.casefold())


def _same(said: str, has: str) -> bool:
    """work and workplace, drives and drive."""
    return said == has or min(len(said), len(has)) > 3 and (has.startswith(said) or said.startswith(has))


def picked_of(home: Mapping, choice: str, number: int) -> Mapping | None:
    """The choice that is meant: by its number in the answer, else the one that is open on the page."""
    chosen = home["choices"]
    if number and not 1 <= number <= len(chosen):
        raise SpecError(f"the household on the screen has {len(chosen)} choices, so there is no number {number}")
    return chosen[number - 1] if number else next((c for c in chosen if c["id"] == choice), None)


def _facts(facts: Sequence[Mapping]) -> list[str]:
    said = [f"{f['says']} {f['value']}{' ' + f['unit'] if f['unit'] else ''}" for f in facts]
    return [f"- {'; '.join(said)}"] if said else []


def _trip(trip: Mapping, places: Mapping[str, str]) -> str:
    when = "" if trip["leave"] is None else f"{clock(trip['leave'] / 60)} "
    way = " to ".join(places.get(str(trip[end]), "?") for end in ("from", "to"))
    minutes = "" if trip["minutes"] is None else f", {trip['minutes']:g} minutes"
    by = f", {trip['mode']['says']}" if trip["mode"] else ""
    return f"- {when}{way}, for {trip['for'] or 'a purpose that is not named'}{by}{minutes}"


def _choice(c: Mapping) -> str:
    who = f" (person {', '.join(map(str, c['who']))})" if c["who"] else ""
    chance = "" if c["chance"] is None else f", {c['chance']:.1%}"
    later = f". {c['now']['why']} It is now {c['now']['says']}" if c["now"] else ""
    return f"{c['model']}{who}: {c['took']}{chance}{later}"


def _why(c: Mapping, its: Mapping) -> list[str]:
    """What the choice was made from, and what adds to the utility of each option."""
    out = [f"Why {c['model']} came out as {c['took']}:"]
    options = its["options"]
    if options is None:
        return [*out, f"It can't be worked out again. {its['why']}"]
    took, chances = options["took"], options["chance"]
    order = sorted(range(len(chances)), key=lambda k: -(chances[k] or 0))
    shown = [*order[:OPTIONS], *([took] if took in order[OPTIONS:] else [])]
    for k in shown:
        parts = [(p["says"], p["adds"][k]) for p in options["parts"] if p["adds"][k]]
        parts.sort(key=lambda part: -abs(part[1]))
        adds = "; ".join(f"{says} {adds:+.2f}" for says, adds in parts[:PARTS]) or "nothing"
        more = f"; and {len(parts) - PARTS} smaller parts" if len(parts) > PARTS else ""
        utility = options["utility"][k]
        total = "can't be chosen" if utility is None else f"utility {utility:.2f}"
        draw = (
            "" if options["draw"] is None or options["draw"][k] is None else f", random draw {options['draw'][k]:+.2f}"
        )
        mark = ", CHOSEN" if k == took else ""
        out.append(f"- {options['says'][k]}: {(chances[k] or 0):.1%}{mark} ({total}{draw}). Adds: {adds}{more}")
    if len(order) > len(shown):
        out.append(f"- and {len(order) - len(shown)} options that are less likely")
    out.append(
        "The option with the highest utility plus random draw is chosen, so a less likely one can be."
        if options["draw"] is not None
        else "An option is drawn by its probability, so a less likely one can be chosen."
    )
    return [*out, *its["notes"]]


def shared(project: Path) -> tuple[bool, str]:
    """Whether the chat may be told of the household on the screen; and where project.yaml says so but it may not, why."""
    if not ai_chat.of(project).simulated:
        return False, ""
    try:
        by = survey_of(project)
    except (ChoicegraphError, OSError):  # a project that can't be read: whose households they are is not known
        return (
            False,
            f"{ai_chat.KEY}: counts once the project can be read: choicegraph check says what is wrong.",
        )
    if by:
        return False, (
            f"{ai_chat.KEY}: does not count here: the households of this project are records of a survey, as {by} says, and not "
            "simulated ones."
        )
    return True, ""


def survey_of(project: Path) -> str:
    """What uses this project as its survey, such as estimations/modes of the project that it extends; "" where nothing does."""
    from ..core.validation import data_used_before

    decl = ProjectDecl.load(project)
    uses = {survey: sorted(by)[0] for survey, by in data_used_before.find(decl).surveys.items()}
    with suppress(ChoicegraphError, OSError):  # one that can't be read says so where it is used
        uses |= {m.survey.project: validation.FILE for m in validation.read(decl.chain).measures if m.survey}
    return next((by for survey, by in uses.items() if survey.resolve() == project.resolve()), "")
