"""Every project that is open in the app on this computer, behind one connection of an AI assistant (`choicegraph mcp` without a folder).

Each tool gets one parameter more, project. Left out, it is the project that the person looks at, which ui/open_tabs.py knows; a tool that
writes or runs something asks for a name where several are open. What is open is looked up at each call, so a project that is opened
later is there without connecting again, and one whose app has ended is not.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Annotated, ParamSpec, TypeVar

from pydantic import Field

from ..errors import SpecError
from ..ui import open_apps
from . import connect
from .answers import WAIT, Chat

NONE = (
    "No project is open in choicegraph, so there is nothing to ask of. The person can open one: with the choicegraph app, or by typing "
    "`choicegraph ui` in its folder. Then ask again; there is nothing to connect."
)
P = ParamSpec("P")
R = TypeVar("R")


@dataclass(frozen=True)
class Project:
    name: str  # as the AI calls it
    root: str
    flow: str | None
    app: open_apps.Found


class OpenProjects:
    """The chats of the projects that are open. Several threads may ask at once, each of its own project."""

    def __init__(self, wait: float = WAIT) -> None:
        self._wait = wait
        self._chats: dict[tuple[str, str | None], Chat] = {}
        self._lock = Lock()
        self._now: ContextVar[tuple[Project, Chat]] = ContextVar("project")

    # ------------------------------------------------------------------ of the call that is being answered
    @property
    def name(self) -> str:
        return self._now.get()[0].name

    @property
    def chat(self) -> Chat:
        return self._now.get()[1]

    @contextmanager
    def of(self, called: str, by_name: bool) -> Iterator[None]:
        """Answer about the project of this name; by_name: where several are open, one has to be named."""
        its = self._pick(called, by_name)
        with self._lock:
            chat = self._chats.get((its.root, its.flow))
            if chat is None:
                chat = self._chats[its.root, its.flow] = Chat(its.root, its.flow, self._wait)
        token = self._now.set((its, chat))
        try:
            yield
        finally:
            self._now.reset(token)

    def _pick(self, called: str, by_name: bool) -> Project:
        have = self.open()
        if not have:
            raise SpecError(NONE)
        names = ", ".join(p.name for p in have)
        if called:
            wanted = _plain(called)
            found = [p for p in have if _plain(p.name) == wanted] or [p for p in have if wanted in _plain(p.name)]
            if len(found) != 1:
                raise SpecError(
                    f"no open project is {called!r}. Open now: {names}. The person can open another one in choicegraph"
                )
            return found[0]
        if len(have) == 1:
            return have[0]
        if by_name:
            raise SpecError(
                f"several projects are open: {names}. Say which with project; ask the person if it is not clear"
            )
        seen = looked_at(have)
        if seen is None:
            raise SpecError(
                f"several projects are open, and the person looks at none: {names}. Ask which, and say it with project"
            )
        return seen

    def open(self) -> list[Project]:
        """Every open project, each with a name of its own."""
        out: list[Project] = []
        for app, root, flow in open_apps.running():
            if any((p.root, p.flow) == (root, flow) for p in out):
                continue  # two apps have it
            name, taken = connect.name_of(Path(root)), {p.name for p in out}
            own = next(n for n in (name, *(f"{name}-{k}" for k in range(2, len(taken) + 3))) if n not in taken)
            out.append(Project(own, root, flow, app))
        return out

    def listed(self) -> str:
        """Which projects are open, for about_project."""
        have = self.open()
        return f"Open now: {', '.join(p.name for p in have)}." if len(have) > 1 else ""

    def close(self) -> None:
        for chat in self._chats.values():
            chat.app.close()


def looked_at(projects: list[Project]) -> Project | None:
    """The one whose page the person has in front, or had last."""
    seen = []
    for its in projects:
        try:
            page = its.app.ask("there")
        except SpecError:  # its app ends now
            continue
        if page.get("open"):
            seen.append((bool(page.get("shown")), -float(page.get("away") or 0), its))
    return max(seen, key=lambda s: s[:2])[2] if seen else None


def _plain(name: str) -> str:
    return "".join(c for c in name.casefold() if c.isalnum())


PROJECT = Annotated[
    str, Field(description="One of the open projects, by its name. Empty: the one that the person looks at")
]


def with_project(projects: OpenProjects, fn: Callable[P, R], by_name: bool, wrong: type[Exception]) -> Callable[..., R]:
    """The tool, with the parameter project. wrong: the error that the protocol tells the AI of."""

    def answered(*args: P.args, **given: P.kwargs) -> R:
        called = str(given.pop("project", "") or "")
        try:
            context = projects.of(called, by_name)
            context.__enter__()
        except SpecError as exc:
            raise wrong(str(exc)) from None
        try:
            return fn(*args, **given)
        finally:
            context.__exit__(None, None, None)

    sign = inspect.signature(fn, eval_str=True)
    more = inspect.Parameter("project", inspect.Parameter.KEYWORD_ONLY, default="", annotation=PROJECT)
    answered.__name__, answered.__doc__ = fn.__name__, fn.__doc__
    answered.__signature__ = sign.replace(parameters=[*sign.parameters.values(), more])  # type: ignore[attr-defined]
    answered.__annotations__ = {n: p.annotation for n, p in sign.parameters.items()} | {"project": PROJECT}
    return answered
