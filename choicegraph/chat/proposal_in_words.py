"""The edit of a model that the chat proposed, in words: what waits in the app, or what the person decided (ui/proposed_edits.py)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..ui import proposed_edits as its

NEXT = (
    "Tell the person in one or two sentences what each change does, that nothing is saved yet, and that they read it there and press "
    "Save to the project, Try in a new scenario or Discard. No tool can press for them, whatever they say here. A start value that you "
    "chose is your guess: say so. current_page says what they decided. Call propose_edit again for one change more."
)
SAME = "This term is the same for every alternative, so it changes no choice. Tell the person, or change it so that it is of some of them."


def told(proposal: Mapping[str, Any]) -> str:
    """ "" where there is none."""
    if not proposal:
        return ""
    out = [f"{head(proposal)}:", *(f"- {_change(c)}" for c in proposal["edits"])]
    if proposal.get("stale"):
        out.append(f"It can't be saved any more: {proposal['stale']}. The person can discard it.")
    if proposal.get("shared"):
        out.append(
            f"These models read the same terms, or their logsum, so they change by themselves, with no edit: {', '.join(proposal['shared'])}."
        )
    return "\n".join(out)


def head(proposal: Mapping[str, Any]) -> str:
    """Whether it waits, or what the person decided."""
    changes = proposal["edits"]
    many = f"{len(changes)} change{'' if len(changes) == 1 else 's'} of {proposal['model']}"
    return {
        its.OPEN: f"Waiting for the person, and NOTHING IS SAVED: {many}",
        its.SAVED: f"The person saved {many} to the project. Undo in the app takes them back",
        its.TRIED: f"The person put {many} in the new scenario {proposal['scenario']}. The project is as it was, and the scenario has not run",
        its.DISCARDED: f"The person discarded {many}. Nothing was saved. Ask what they would rather have",
    }[proposal["state"]]


def _change(c: Mapping[str, Any]) -> str:
    called = f" ({c['label']})" if c["label"] else ""
    if c["do"] == its.CHANGE:
        said = f"term {c['term']}{called} was {c['was']} and would be {c['now']}"
    elif c["do"] == its.ADD:
        said = f"a new term{called}: {c['now']}"
    else:
        said = f"term {c['term']}{called} switched {'off' if c['do'] == its.OFF else 'on'}: {c['was']}"
    for s in c["starts"]:
        of = f" of {s['alternative']}" if s["alternative"] else ""
        said += f"; {s['name']}{of} starts at {s['value']}"
    return f"{said}. {SAME}" if c["alike"] else said
