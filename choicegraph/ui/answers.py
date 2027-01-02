"""What the app answers the page of a project, however the question comes: over HTTP (server.py), or inside a browser tab. The
first page, which opens and makes projects, has answers of its own (first_page.py).

    GET project         the project: name, parents, flows, check's problems
    GET steps           the run order
    GET graph?flow=     the model system as the Run screen draws it (core.check.draw_graph.as_dict); flow: another one of run:
    GET page/tables                     what the tables hold, as a page to save: {name, text} (saved_page.py)
    GET flow?name=      the run order and check's problems of another flow of run:, for the Run screen
    GET step?id=&file=  one step and its model (file: another spec the step reads)
    GET names?id=&file=   every name that a formula of that spec can read, for the list beside one that is written (formula_names.py)
    GET add             the steps that can be added, and what a new one can be about (add_step.py)
    GET add?name=&from=&after=   what would not fit of one, which adds nothing
    GET arrange?flow=   the stages, loops and steps of a flow of run:, for the page that puts them in order (arrange.py)
    GET calibrations    the calibrations the project can run, for the Run screen
    GET calibration?name=   what one would do: its targets, what it may move, the steps it runs again (calibration_list.py)
    GET calibration/...     start, target, numbers, picked, setup: what the page that sets one up asks (calibration_setup.py)
    GET summary/...          start, shown: a summary, from what it can count to what it says of a run (summary_edit.py)
    GET validation/...       state, setup, target, areas, surveys, results: the validation of the base run, from setting it up to
                             what it found (validation_setup.py), and going: the comparison that the app started (run_validation.py)
    GET estimation/...      start, survey, numbers, picked, setup, plan, report, listed, specifications, pair, ahead, terms: an estimation, from setting it up to what it
                             found (estimation_setup.py), and going: the one that the app started (run_estimation.py)
    GET settings?page=  one page of the project's own settings: constants (settings_pages.py)
    GET log             who changed what, when: q, who, on, n (change_log_page.py)
    GET defaults/start  what is otherwise than where the log begins (new_defaults.py)
    GET disk            the runs, what they take and what of them can go (disk_page.py)
    GET assistants      how the AI assistants of this computer stand with the project, for the page Connect to AI (connect_to_ai.py)
    GET scenarios       what every scenario changes, side by side; scenarios/problems: those that would not run;
                             scenarios/notes: what to know of what they change for one group of people;
                             scenarios/numbers?model=   the coefficients that a row can be of; scenarios/row?id=   a row that no
                             scenario has yet; scenarios/folder?name=&from=
                             what one made from a folder of the inputs says (scenario_sheet.py); scenarios/stale?name=   which
                             of its saved runs an edit put out of date (scenario_runs.py); scenarios/promotion?name=&keep=&others=
                             the tree and the runs as they would be with this one made the project (promote_in_app.py);
                             scenarios/own?name=   what is asked before it is saved as a project of its own, and
                             scenarios/own/files?name=&along=   the input files that would go with it (scenario_as_project.py)
    GET find/start      what a search for a value can change and watch; find/search?name=: one, and its runs so far (find.py)
    GET files           every file of the project, and in how many lines each differs (files_page.py)
    GET file?name=      one of them, line by line
    GET signature       changes when a file of the project changes; the page asks every two seconds. proposal: the same of what an AI
                             assistant proposes
    GET proposal        the edit of a model that an AI assistant proposes, and how it stands (proposed_edits.py)
    POST propose        one change of it, from a chat on this computer, which is checked and not written
    POST proposal       what the person decided on its card: save, try in a scenario, or discard
    POST here           a tab of the app says which page it shows; the answer may send it to another (open_tabs.py)
    POST at_work        what an AI chat on this computer does now, for the mascot (ai_at_work.py)
    GET there           the page that the person looks at, for an AI chat on this computer (chat/open_page.py)
    POST go             take the tab in front to {place}, or put a ring around what {point} names, for the same chat
    GET changes         what the project changes in its models and steps, one change at a time (change_history.py)
    GET runs            the saved runs, what the Run form can tick, and what the app was asked to run (run_queue.py)
    GET carry?run=      what carrying on from a saved run would run again after an edit, and what it takes from it (continue_run.py)
    GET study?name=     what a study would run, and how much of it is there (run_study.py)
    GET progress?name=  how a saved run went, or goes: its steps with their times, the passes of its loops, its log (run_queue.py)
    GET run?name=       one saved run: its steps, its summaries, what an edit made stale (one_run_results.py), and
                             the report of a calibration (calibration_results.py)
    GET against         a comparison with an ActivitySim run: what the last one found, and the one that goes (compare_activitysim.py)
    GET against/model?name=   why the first choices of one model that differ came out as they did
    GET data/check      the check of the input data: the one that goes, and what the last one found (data_check.py)
    GET get             the command that brings missing files that the app started last: how it goes, or went (fetch_files.py)
    GET dashboard?base=&runs=a,b&filters={table: expression}&anyway=a   runs beside a base, for the Results screen
    GET compare_results/...   runs, reading, columns, values, rows, spread, could, map, beside: what else that screen asks (compare_results.py)
    GET households?run=&sort=&page=   the households of a saved run, a page of them, for the Explain screen (households.py)
    GET household?run=&id=   one of them: its people, their trips and stays, its cars, and every choice behind them
    GET choice?run=&id=&choice=   one of these choices: all that it was made from
    GET choice/curve?run=&id=&choice=&by=   its probabilities, if only the column `by` were another
    GET model?run=&model=&option=&filters=   the models of a saved run, and one of them: its options, and who chose each (whole_model.py)
    GET model/why?by=&group=   from the share of everyone to that of a group: what each part of the utility adds
    GET model/curve?by=        the shares, if only the column `by` were another
    GET map?run=        where the run's zones are, and what they are called
    GET network?base=&run=&anyway=   what the roads and the transit lines carry in one run, or in two, by period (network.py)
    GET network/at?what=&of=   one of them: a link, the lines at one place, or a line, and who uses it
    GET network/who?what=&by=&value=   one group of people on all the roads, or on all the lines
    GET network/homes?run=&what=&of=&time=   where those live who use one road, or one line, of a run
    POST dashboard/segment   add a segment to segments.yaml ({name, filters, description, replace, seen}; dry: only say its lines)
    POST dashboard/save      write the tables of {base, runs, segment}, as `choicegraph compare` does
    POST log/back       go back by the change log: {id, one, head}; dry: true only says what would change
    POST defaults       make changes of the list the project's new defaults: {items, name}, or {undo} (new_defaults.py); dry: true only
                             says what goes with them
    POST disk           delete what was ticked: {picks: [[kind, run], ...]}; dry: true only says what it would free
    POST assistants     {do}: connect the Claude desktop app, or start and stop the address for the others (connect_to_ai.py)
    POST edit           one edit of a model's files: {step, file, op, ...} (spec_edits.py); answers the step again. Or of a settings
                             file of the project: {file, op: set_key, path, value, was}, {file, op: set_text, text, was}
                             (settings.py); page: answers that page of settings again
    POST calibration    one edit of a calibration's files: {op, name, ...} (calibration_edit.py)
    POST summary        one edit of the project's summaries: {op, name, summary} (summary_edit.py)
    POST validation     one edit of the validation file and its CSVs: {op, measure, ...} (validation_edit.py)
    POST validate       start `choicegraph validate`; {stop: true} stops it
    POST estimation     one edit of an estimation's files: {op, name, ...} (estimation_edit.py)
    POST estimate       start `choicegraph estimate` ({name, specification: one of its own}); {stop: true} stops it
    POST terms          one edit of a model as a specification has it, or that taken back: {estimation, specification, step, file, op, ...}
                        (specification_terms.py)
    POST promote        make a scenario the project: {name, keep: what the project is called as a scenario from then on, others: keep
                             or follow} (promote_in_app.py)
    POST own            save a scenario as a project of its own, beside this one: {name, as, along: with those that start from
                             it, inputs: with a copy of the input files} (scenario_as_project.py)
    POST against        start `choicegraph compare activitysim` ({output, base_seed, model}); {stop: true} stops it
    POST data/check     start `choicegraph check --data` ({scenario}: whose data, none for the project's); {stop: true} stops it
    POST get            start the project's command for missing files ({name, command}: as the page showed it); {stop: true} stops
                             it; {close: true} forgets the one that ended, and {close: true, remove: true} removes what it left
    POST folder         open the project's folder in Finder, or what the computer has for it (open_folder.py)
    POST undo           take changes back: {items: [ids]}, {step}, {all: true}, {bring_back: true}; open: {step, file}:
                             answers that step again too; {last: true, open}: the last edit of it, again: make that again;
                             {turned: true}: the scenario that was made the project
    POST run            start what the Run form asks for (commands.py): `choicegraph run` and `choicegraph study`, one after the
                             other, `choicegraph calibrate`, or `choicegraph find` ({find: {...}}); replace: the saved runs that they may replace. dry: only say the
                             commands, how many runs they make and which saved runs make way
    POST stop           stop all that the app was asked to run; {name}: that run alone, and the others go on

An answer is a status, as HTTP has them, and a text in JSON. 409 is a no: a run that cannot be read or an edit that cannot be made,
with nothing written and the reason for the page to show.
"""

from __future__ import annotations

import gc
import json
from collections.abc import Callable, Mapping
from functools import partial
from http import HTTPStatus
from typing import Any

from ..core.editing import change_log
from ..errors import ChoicegraphError
from ..machine.files import insist
from . import (
    add_step,
    calibration_edit,
    calibration_setup,
    change_log_page,
    compare_activitysim,
    compare_results,
    continue_run,
    data_check,
    disk_page,
    estimation_edit,
    estimation_setup,
    files_page,
    find,
    formula_names,
    households,
    network,
    new_defaults,
    open_folder,
    promote_in_app,
    run_study,
    saved_page,
    scenario_as_project,
    scenario_runs,
    scenario_sheet,
    settings_pages,
    specification_terms,
    summary_edit,
    validation_edit,
    validation_setup,
)
from .ai_at_work import AtWork
from .background_command import refuse_beside
from .connect_to_ai import Assistants
from .open_tabs import OpenTabs
from .project_view import Workspace
from .proposed_edits import Proposed
from .without_commands import in_app
from .work_line import WorkLine

# the orders that change settings files of the project: each is an entry of its change log
CHANGES = {
    "edit",
    "calibration",
    "summary",
    "validation",
    "estimation",
    "terms",
    "promote",
    "undo",
    "dashboard/segment",
    "log/back",
    "defaults",
}


def error(status: int, why: str) -> tuple[int, str]:
    return status, json.dumps({"error": why})


def said(answer: Callable[[str, Any], object], route: str, given: Any) -> tuple[int, str]:
    """What `answer` gives to a route, or why it can't."""
    try:
        value = answer(route, given)
        text = json.dumps(value, default=str)
    except ChoicegraphError as exc:
        return error(HTTPStatus.CONFLICT, in_app(str(exc)))
    except Exception as exc:
        return error(HTTPStatus.INTERNAL_SERVER_ERROR, f"{type(exc).__name__}: {exc}")
    if value is None:
        return error(HTTPStatus.NOT_FOUND, f"no route {route}")
    return HTTPStatus.OK, text


class Answers:
    def __init__(self, workspace: Workspace) -> None:
        self.workspace = workspace
        self.tabs = OpenTabs()
        self.line = WorkLine(workspace.runner)
        self.at_work = AtWork(self.line.status)
        self.proposed = Proposed(workspace)
        self._seen = ""  # the signature that the change log last looked at
        self.assistants = Assistants(workspace)
        self._read_anew()

    def _read_anew(self) -> None:
        """With nothing read of any saved run yet."""
        self.dashboard = compare_results.Dashboard(self.workspace)
        self.households = households.Households(self.dashboard)
        self.roads = network.Roads(self.dashboard, self.households)

    def _with_other_names(self, act: Callable[[], object]) -> object:
        """Do what gives saved runs other names. On Windows a folder with an open file in it keeps its own."""
        self._read_anew()
        gc.collect()  # a run's tables stay mapped for as long as something that nobody asks for any more holds them
        try:
            return act()
        finally:
            self._read_anew()

    def to_question(self, route: str, query: Mapping[str, str]) -> tuple[int, str]:
        """The answer to GET `route`."""
        return said(self._settled, route, query)

    def to_order(self, route: str, body: dict) -> tuple[int, str]:
        """The answer to POST `route`, once it is done."""
        if route not in CHANGES or body.get("dry"):
            return said(self._done, route, body)
        with change_log.written(self.workspace.root, change_log.APP):
            return said(self._done, route, body)

    def _settled(self, route: str, query: Mapping[str, str]) -> object:
        """The answer, asked for again when a file changed under it: an edit, an undo or a fit may take out a file that was
        there as the question began, and Windows refuses to read one in the instant in which it is replaced or deleted."""
        ask = partial(insist, partial(self._asked, route, query), self.workspace.root)
        try:
            return ask()
        except FileNotFoundError:
            return ask()

    def _asked(self, route: str, query: Mapping[str, str]) -> object:
        ws, name = self.workspace, query.get("name", "")
        match route:
            case "project":
                return ws.project()
            case "steps":
                return ws.steps()
            case "graph":
                return ws.graph(query.get("flow"))
            case "page/tables":
                return saved_page.tables(ws)
            case "flow":
                return ws.of_flow(name)
            case "add":
                return add_step.checked(ws, query) if query.get("name") else add_step.ready(ws)
            case "arrange":
                return ws.arranged(query.get("flow"))
            case "calibrations":
                return ws.calibrations()
            case "calibration":
                return ws.calibration(name)
            case "step":
                return ws.step(query.get("id", ""), query.get("file") or None)
            case "names":
                return formula_names.names_of(ws, query.get("id", ""), query.get("file") or None)
            case "settings":
                return settings_pages.page(ws, query.get("page", ""))
            case "log":
                return change_log_page.shown(ws, query)
            case "disk":
                return disk_page.shown(ws)
            case "assistants":
                return self.assistants.shown()
            case "scenarios":
                return scenario_sheet.sheet(ws)
            case "scenarios/problems":
                return scenario_sheet.problems(ws)
            case "scenarios/notes":
                return scenario_sheet.notes(ws)
            case "scenarios/numbers":
                return scenario_sheet.numbers(ws, query.get("model", ""))
            case "scenarios/row":
                return scenario_sheet.Project(ws, ws._loaded()).row(query.get("id", ""))
            case "scenarios/folder":
                return scenario_sheet.folder(ws, name, query.get("from", ""))
            case "scenarios/stale":
                return scenario_runs.stale(ws, name)
            case "scenarios/promotion":
                return promote_in_app.ahead(ws, query)
            case "scenarios/own":
                return scenario_as_project.asked(ws.root, name)
            case "scenarios/own/files":
                return scenario_as_project.counted(ws.root, name, query.get("along") != "no")
            case "files":
                return files_page.listing(ws)
            case "file":
                return files_page.text_of(ws, name)
            case "against":
                return compare_activitysim.shown(ws)
            case "data/check":
                return data_check.shown(ws)
            case "get":
                return ws.getting.status()
            case "against/model":
                return compare_activitysim.model(ws, name)
            case "signature":
                return {"signature": self._signature(), "proposal": self.proposed.turn}
            case "proposal":
                return self.proposed.shown()
            case "there":
                return self.tabs.front()
            case "changes":
                return {"changes": ws.changes()}
            case "defaults/start":
                return new_defaults.start(ws, query)
            case "runs":
                return ws.runs()
            case "carry":
                return continue_run.ahead(ws, query.get("run", ""))
            case "study":
                return run_study.ahead(ws, name)
            case "progress":
                return ws.runner.of(name)
            case "run":
                return ws.run(name)
        first, _, rest = route.partition("/")
        if first == "dashboard":
            return compare_results.ask(self.dashboard, rest, query)
        if first == "calibration":
            return calibration_setup.ask(ws, self.dashboard.board, rest, query)
        if first == "estimation":
            return estimation_setup.ask(ws, rest, query)
        if first == "validation":
            return validation_setup.ask(ws, self.dashboard.board, self.households, rest, query)
        if first == "find":
            return find.ask(ws, self.dashboard.board, rest, query)
        if first == "summary":
            return summary_edit.ask(ws, self.dashboard.board, rest, query)
        if first == "network":
            return network.ask(self.roads, route, query)
        return households.ask(self.households, route, query)

    def _signature(self) -> str:
        """Of the project's files, which the page asks for all the time: what was changed by hand is logged as it shows."""
        now = self.workspace.signature()
        if now != self._seen and change_log.notice(self.workspace.root):
            self._seen = now
        return now

    def _done(self, route: str, body: dict) -> object:
        ws = self.workspace
        match route:
            case "log/back":
                return change_log_page.would(ws, body) if body.get("dry") else change_log_page.back(ws, body)
            case "defaults":
                return new_defaults.do(ws, body)
            case "disk":
                if body.get("dry"):
                    return disk_page.would(ws, body)
                return self._with_other_names(lambda: disk_page.free(ws, body))
            case "edit":
                args = {k: v for k, v in body.items() if k not in ("step", "file", "op")}
                return ws.edit(str(body.get("step", "")), body.get("file") or None, str(body.get("op")), args)
            case "assistants":
                return self.assistants.do(body)
            case "here":
                does = self.at_work.now(bool(body.get("writes")))
                return {**self.tabs.here(body), "does": does, "line": self.line.now(does, self.at_work.tool())}
            case "at_work":
                ws.runner.of_chat = [str(name) for name in body.get("runs") or ws.runner.of_chat]
                return self.at_work.say(str(body.get("does") or ""), str(body.get("tool") or ""))
            case "go":
                figure = body.get("figure")
                place, point, note, question, zoom, press = (
                    str(body.get(key) or "") for key in ("place", "point", "note", "question", "zoom", "press")
                )
                went = self.tabs.go(
                    place, point, note, question, zoom, press, figure if isinstance(figure, dict) else None
                )
                if went["why"] == "writes":
                    self.at_work.wait_for_save()
                return went
            case "propose":
                return self.proposed.propose(body)
            case "proposal":
                return self.proposed.decide(body)
            case "calibration":
                return calibration_edit.edit(ws, body)
            case "estimation":
                return estimation_edit.edit(ws, body)
            case "summary":
                return summary_edit.edit(ws, body)
            case "validation":
                return validation_edit.edit(ws, body, self.dashboard.board)
            case "validate":
                return ws.validating.stop() if body.get("stop") else ws.validating.start()
            case "estimate":
                return (
                    ws.estimating.stop()
                    if body.get("stop")
                    else ws.estimating.start(str(body.get("name") or ""), str(body.get("specification") or ""))
                )
            case "terms":
                return specification_terms.do(ws, body)
            case "promote":
                return self._with_other_names(lambda: promote_in_app.make(ws, body))
            case "own":
                return scenario_as_project.make(ws.root, body)
            case "folder":
                return open_folder.opened(ws.root)
            case "against":
                return ws.against.stop() if body.get("stop") else ws.against.start(body)
            case "data/check":
                return ws.checking.stop() if body.get("stop") else ws.checking.start(body)
            case "get":
                if body.get("close"):
                    return ws.getting.close(remove=bool(body.get("remove")))
                return ws.getting.stop() if body.get("stop") else ws.getting.start(ws, body)
            case "undo":
                return self._with_other_names(lambda: promote_in_app.back(ws)) if body.get("turned") else ws.undo(body)
            case "run":
                if body.get("dry"):
                    return ws.runner.plan(body)
                refuse_beside(ws.beside)
                ws.getting.forget()
                return ws.runner.start(body)
            case "stop":
                return ws.runner.stop(str(body.get("name") or "") or None)
        first, _, rest = route.partition("/")
        return compare_results.do(self.dashboard, rest, body) if first == "dashboard" else None
