"""Ask in plain words: a language model of the person's own writes a draft from a question, and chooses what to tell of the
answer. choicegraph ships no model and pays for none. It is off until `ask: {model: ...}` stands in local.yaml.

    status(ws)                    whether it is on, which model it is, where that runs, and what is missing
    do(ws, dashboard, body)       {question} -> a draft (what_if.py), checked; {scenario} -> an answer (answer.py), filled in.
                                  dry: only what would be sent, word for word, and to where

What is sent, and nothing else: the question; the name, the note and the present value of each constant; the names of the skims,
and what they are; the scenarios with their descriptions; the names of the summaries. For an answer: the question, what the
scenario changes, and the totals of its run and of the project's (answer.facts). Never a row of a table, a zone, a path, or what
the project is called.

What comes back is data. A draft names things that exist and gives a number for each; it is checked as one made by hand, sent
back once with what is wrong, and written only when the person presses a button. An answer is sentences with holes, which
choicegraph fills with the run's own numbers; one that says a number itself is sent back once, and then choicegraph's own
sentences stand.

The model is asked in the form of Claude's API, by the library `anthropic` (`pip install "choicegraph[ask]"`), imported here only
once somebody asks. `address:` is another server that takes that form, such as Ollama, llama.cpp or LM Studio on the person's
own machine. The key is `key:` of local.yaml, or what the library finds: ANTHROPIC_API_KEY, or the sign-in of `ant auth login`.
Another address gets `key:` alone, never what is in the environment.
"""

from __future__ import annotations

import ipaddress
import json
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from ..core.settings import local
from ..errors import ChoicegraphError, SpecError
from . import answer, what_if
from .scenario_sheet import CONSTANTS, SKIMS

if TYPE_CHECKING:
    from .dashboard import Dashboard
    from .workspace import Workspace

INSTALL = 'pip install "choicegraph[ask]"'
LONGEST = 2000  # letters of a question
CHANGES = "What the scenario changes"
MOST_TOKENS = 16_000  # of an answer, with what the model thinks before it
SECONDS = 180  # that one answer may take
HERE = "this computer"
NO_KEY = "local"  # what a server without keys gets where the library wants one

_DRAFT = """\
You turn a question about a travel demand model into a draft of one scenario. The person sees your draft, may change it, and \
runs it. Another program checks it: it can only change the things listed below.

A change is {"of": ..., "by": ...}.
- of: "constants/NAME" for a constant (one number of a table: "constants/NAME[key]"), or "skims/PATTERN" for skims, the times, \
costs and distances between zones. PATTERN is the name of a skim in the list, or a pattern where * stands for any text and | for \
"or". Every part between | has to match a skim. Two changes must not match the same skim.
- by: "+50%" or "-20%" of what the project has now, or a number: what the constant becomes, or what the skims are multiplied \
by. Use 0 for "free". Give the final value once: two changes of one thing are refused.

What a change can't do: it holds for everybody, everywhere and at every time of day. So a change for one group of people, one \
place, one route, one hour or one day can't be drafted, nor can a new line, road, building or rule, unless a constant or a skim \
in the list is about just that.

Rules:
- Draft only what the list can say. Never use a thing that stands for something else as if it were the thing asked about.
- If the list can say a part of the question, draft that part and put what is left out in "cannot".
- If it can say nothing of it, give no changes and say why in "cannot".
- If the question gives no amount, or can be read in more than one way, choose the most likely reading and say it in "assumed".
- If a scenario in the list already does what is asked, name it in "scenario".
- "cannot" and "assumed" are short plain sentences for somebody who does not know the names of skims.
- "name" is a short name of small letters, digits and _.

Answer with one JSON object and nothing else:
{"name": "free_transit", "changes": [{"of": "skims/*_FAR", "by": "0"}], "cannot": [], "assumed": [], "scenario": ""}
"""

_ANSWER = """\
You choose what to tell of the results of a travel demand model. A person asked a question, a scenario was run, and below are \
facts: numbers of the project as it is and of the scenario. Write two to five short sentences that answer the question, for \
somebody who does not know the model. Start with what answers it most directly.

You never write a number. Where one belongs, write the name of its fact between braces, and another program puts the words \
there: {f3} becomes "went from 4.0% to 11.6% (+7.6 points)". So a sentence reads: "The share of trips by bus {f3}." Each sentence has \
one or two such holes, and right before each one it says what the number is of.

Rules:
- No digits, no words for how much, and no words for which way it went (more, less, rose, fell, doubled, most) outside a hole. \
The hole says it.
- Use the facts that answer the question. Prefer those with "sure": true. One with "sure": false could be chance: use it only \
when the question is about it.
- Don't say why something happened, and don't advise.
- If no fact is about a part of the question, say so in "missing", in one plain sentence. Else leave it empty.

Answer with one JSON object and nothing else:
{"sentences": ["The share of trips by bus {f3}."], "missing": ""}
"""

_TEXTS = {"type": "array", "items": {"type": "string"}}


def _object(**keys: dict) -> dict:
    return {"type": "object", "properties": keys, "required": list(keys), "additionalProperties": False}


_TEXT = {"type": "string"}
_SHAPES = {
    _DRAFT: _object(
        name=_TEXT,
        changes={"type": "array", "items": _object(of=_TEXT, by=_TEXT)},
        cannot=_TEXTS,
        assumed=_TEXTS,
        scenario=_TEXT,
    ),
    _ANSWER: _object(sentences=_TEXTS, missing=_TEXT),
}


# ---------------------------------------------------------------------- the model
@dataclass(frozen=True)
class Model:
    """What `ask:` of local.yaml says."""

    name: str
    address: str  # "": Claude's own API
    key: str

    def client(self) -> Any:
        """The library's client, to the address that the questions go to."""
        try:
            import anthropic
        except ImportError:
            raise SpecError(f"Ask needs one more library: {INSTALL}") from None
        more: dict[str, Any] = {"timeout": SECONDS, "max_retries": 1}
        if not self.address:
            try:
                return anthropic.Anthropic(api_key=self.key or None, **more)
            except anthropic.AnthropicError as exc:  # its own settings name a sign-in that is not there
                raise SpecError(_without(self.key, str(exc))) from None
        # another server gets the key of local.yaml, and nothing that the environment holds for Claude's API
        extra = [x.partition(":")[0].strip() for x in os.environ.get("ANTHROPIC_CUSTOM_HEADERS", "").split("\n")]

        def only_ours(request: Any) -> None:
            for name in filter(None, extra):
                request.headers.pop(name, None)

        # and what is on this computer is not asked by way of a proxy
        outside = _where(self.address) != HERE
        http = anthropic.DefaultHttpxClient(event_hooks={"request": [only_ours]}, trust_env=outside)
        return anthropic.Anthropic(base_url=self.address, api_key=self.key or NO_KEY, http_client=http, **more)


def model_of(ws: "Workspace") -> Model:
    said = local.read(ws.root).ask
    return Model(*(str(said.get(key) or "").strip() for key in ("model", "address", "key")))


def _where(address: str) -> str:
    """Where a server is, as the page says it."""
    host = urlsplit(address).hostname or address
    try:
        here = ipaddress.ip_address(host).is_loopback
    except ValueError:
        here = host == "localhost"
    return HERE if here else host


def status(ws: "Workspace", quick: bool = False) -> dict:
    """{on, model, where, here: it runs on this computer, lacks: what is missing, in words}. quick: not where and lacks, which
    the library knows: its first import takes a second or two."""
    if sys.platform == "emscripten":  # a browser tab, which has no library to ask with
        return {"on": False, "model": "", "where": "", "here": False, "lacks": ""}
    model = model_of(ws)
    out = {"on": bool(model.name), "model": model.name, "where": "", "here": False, "lacks": ""}
    if not model.name or quick:
        return out
    try:
        client = model.client()
    except ChoicegraphError as exc:
        return {**out, "lacks": str(exc)}
    where = _where(str(client.base_url))
    out |= {"where": where, "here": where == HERE}
    if not (client.api_key or client.auth_token or client.credentials):
        out["lacks"] = "There is no key for it: run ant auth login, set ANTHROPIC_API_KEY, or give a key in local.yaml"
    return out


# ---------------------------------------------------------------------- what is sent
def _of_the_project(ws: "Workspace") -> tuple[str, int]:
    """What a draft can be made of, as text, and how many names it has."""
    loaded = ws._loaded()
    things = what_if.Things(ws, loaded)
    from .scenario_sheet import _columns

    constants, known = [], []
    for thing in things:
        if thing.id.startswith(f"{CONSTANTS}/"):
            each = (
                "" if len(thing.rows) == 1 else f", for {', '.join(row.partition('[')[2][:-1] for row in thing.rows)}"
            )
            constants.append(f"{thing.id} = {thing.base}{each}" + (f"   # {thing.note}" if thing.note else ""))
        else:
            known.append(f"{thing.id}: {thing.says}" + (f" (now {thing.base})" if thing.base else ""))
    ran = [
        (f"{c.name} (starts from {c.extends})" if c.extends else c.name, c.raw.get("description")) for c in _columns(ws)
    ]
    asked = [f"{name}: {says}" if isinstance(says, str) and says else name for name, says in ran]
    summaries = sorted({name for p in loaded.declarations.packages.values() for name in p.summaries})
    parts = {
        "Constants, with what they are now": constants,
        "Skims, by what they are": known,
        "The names of all skims": [", ".join(things.skims)] if things.skims else [],
        "Scenarios that are there": asked,
        "What a run reports, by name": [", ".join(summaries)] if summaries else [],
    }
    names = len(constants) + len(things.skims) + len(asked) + len(summaries)
    return "\n\n".join(f"{title}:\n" + ("\n".join(lines) or "none") for title, lines in parts.items()), names


def _body(model: Model, system: str, text: str) -> dict:
    """The request, whole. The shape of the answer goes along where the server is Claude's own: others may not know it."""
    out: dict[str, Any] = {
        "model": model.name,
        "max_tokens": MOST_TOKENS,
        "system": system,
        "messages": [{"role": "user", "content": text}],
    }
    if not model.address:
        out["output_config"] = {"format": {"type": "json_schema", "schema": _SHAPES[system]}}
    return out


def _preview(ws: "Workspace", model: Model, body: Mapping, names: int) -> dict:
    """What would be sent, word for word, and to where."""
    return {**status(ws), "names": names, "sent": f"{body['system']}\n{body['messages'][0]['content']}"}


def _reply(model: Model, body: Mapping) -> dict:
    """The model's answer, as the object that it was asked for."""
    client = model.client()
    where = _where(str(client.base_url))
    import anthropic

    try:
        said = client.messages.create(**body)
    except anthropic.AuthenticationError:
        raise SpecError(f"{where} does not take the key: look at Ask under Project, This machine") from None
    except anthropic.PermissionDeniedError:
        raise SpecError(f"the key for {where} may not use {model.name}") from None
    except anthropic.NotFoundError:
        raise SpecError(f"{where} has no model {model.name!r}") from None
    except anthropic.RateLimitError:
        raise SpecError(f"{where} says that it was asked too often; try again in a minute") from None
    except anthropic.APITimeoutError:
        raise SpecError(f"{where} gave no answer in {SECONDS // 60} minutes") from None
    except anthropic.APIStatusError as exc:
        raise SpecError(f"{where} answered with an error: {_without(model.key, str(exc.message))}") from None
    except anthropic.APIConnectionError:
        raise SpecError(f"nothing answers at {where}. Is it running, and is the address right?") from None
    except TypeError as exc:  # the library found no key
        raise SpecError(_without(model.key, str(exc).split("\n")[0])) from None
    if said.stop_reason == "refusal":
        raise SpecError(f"{model.name} would not answer this")
    if said.stop_reason == "max_tokens":
        raise SpecError(f"{model.name} wrote on and on, and did not come to an end")
    return _object_in("".join(block.text for block in said.content if block.type == "text"), model)


def _without(key: str, text: str) -> str:
    return (text.replace(key, "...") if key else text)[:300]


def _object_in(text: str, model: Model) -> dict:
    """The JSON object in a text: a model on one's own machine may write words around it."""
    start = text.find("{")
    try:
        found = json.JSONDecoder(strict=False).raw_decode(text[start:])[0] if start >= 0 else None
    except ValueError:
        found = None
    if not isinstance(found, dict):
        raise SpecError(
            f"{model.name} did not answer in the form that it was asked for; ask again, or pick another model"
        )
    return found


# ---------------------------------------------------------------------- a question
def _texts(value: object, most: int = 6) -> list[str]:
    given = value if isinstance(value, list) else [value] if isinstance(value, str) else []
    return [" ".join(str(x).split())[:400] for x in given if isinstance(x, (str, int, float)) and str(x).strip()][:most]


def drafted(ws: "Workspace", question: str, said: Mapping) -> dict:
    """What the model said as a draft, checked: only things that exist and a number for each come through."""
    given = said.get("changes")
    changes = [
        {"of": str(c.get("of") or "")[:300], "by": str(c.get("by") if c.get("by") is not None else "")[:40]}
        for c in (given if isinstance(given, list) else [])
        if isinstance(c, Mapping)
    ][: what_if.MOST]
    loaded = ws._loaded()
    name = what_if._unused(loaded, what_if._name_for(str(said.get("name") or "asked")))
    draft = {"name": name, "description": "", "question": question, "changes": changes}
    found = what_if.checked(ws, draft, lint=True)
    from ..core.settings import scenarios

    same = str(said.get("scenario") or "").strip()
    return {
        "draft": draft,
        "problems": found["problems"],
        "cannot": _texts(said.get("cannot")),
        "assumed": _texts(said.get("assumed")),
        "scenario": same if same in scenarios.names(loaded.decl.chain) else "",
    }


def _question(ws: "Workspace", body: Mapping) -> dict:
    question = " ".join(str(body.get("question") or "").split())
    if not question and not body.get("dry"):
        raise SpecError("write a question first")
    if len(question) > LONGEST:
        raise SpecError(f"a question has at most {LONGEST} letters")
    model = _on(ws)
    listed, names = _of_the_project(ws)
    text = f"{listed}\n\nThe question:\n{question or '(your question)'}"
    request = _body(model, _DRAFT, text)
    if body.get("dry"):
        return _preview(ws, model, request, names)
    said = _reply(model, request)
    out = drafted(ws, question, said)
    if not out["problems"]:
        return {**out, "tries": 1}
    again = f"{text}\n\nYour draft was:\n{json.dumps(said)}\n\nIt was refused:\n- " + "\n- ".join(out["problems"])
    said = _reply(model, _body(model, _DRAFT, f"{again}\n\nWrite the whole draft again, with this put right."))
    return {**drafted(ws, question, said), "tries": 2}


def _on(ws: "Workspace") -> Model:
    model = model_of(ws)
    if not model.name:
        raise SpecError("Ask is off: name a language model under Project, This machine")
    return model


# ---------------------------------------------------------------------- an answer
def _answer(ws: "Workspace", dashboard: "Dashboard", body: Mapping) -> dict:
    from .scenario_sheet import column_of

    scenario = str(body.get("scenario") or "")
    model, column = _on(ws), column_of(ws, scenario)
    found, runs = answer.asked_of(dashboard, scenario)
    question = what_if.question_of(column.text) or str(column.raw.get("description") or scenario)
    changes = "\n".join(
        f"{row}: {cell.text}" for row, cell in column.cells().items() if row.startswith((CONSTANTS, SKIMS))
    )
    facts = "\n".join(
        json.dumps(
            {"fact": f.id, "of": f.table, **({"row": f.row} if f.row else {}), "was": s["was"], "now": s["now"], "sure": f.clear is not False},
            ensure_ascii=False,
        )
        for f in found
        for s in (f.said,)
    )  # fmt: skip
    start = column.extends
    title = f"What the scenario changes in the scenario {start}, which the facts call `was`" if start else CHANGES
    text = f"The question:\n{question}\n\n{title}:\n{changes or scenario}\n\nThe facts:\n{facts}"
    request = _body(model, _ANSWER, text)
    if body.get("dry"):
        return _preview(ws, model, request, len(found))
    wrong: list[str] = []
    for _ in range(2):
        said = _reply(model, request)
        sentences, missing = _texts(said.get("sentences"), 7), _texts(said.get("missing"), 1)
        wrong = answer.faults(sentences, found) if sentences else ["there are no sentences"]
        if not wrong:
            break
        again = f"{text}\n\nYou wrote:\n{json.dumps(said, ensure_ascii=False)}\n\nIt was refused:\n- " + "\n- ".join(
            wrong
        )
        request = _body(model, _ANSWER, f"{again}\n\nWrite it again, with this put right.")
    if wrong:  # choicegraph's own sentences stand, and what is missing is still worth saying
        return {**runs, "sentences": answer.filled(answer._alone(found), found), "missing": "", "own": True}
    return {**runs, "sentences": answer.filled(sentences, found), "missing": " ".join(missing), "own": False}


def do(ws: "Workspace", dashboard: "Dashboard", body: Mapping) -> dict:
    return _answer(ws, dashboard, body) if body.get("scenario") else _question(ws, body)
