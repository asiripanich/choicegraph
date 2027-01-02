"""Every key of every settings file has its place in the app (issue 723): whoever sets a project up opens no file.

A key that is new in schema.py fails here until it stands in one of the lists: IN_THE_APP, with the place where it is
changed; NOT, with the reason why it is not; or LATER, with the issue that brings its place. For the pages of the Project
tab the app itself is asked which keys it has rows for. "Edit as text" on the Files page is no place: it is the last way out.
"""

import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest

from choicegraph import schema
from choicegraph.ui import change_history, settings, settings_changed, settings_pages
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

STATIC = Path(settings_pages.__file__).parent / "static"

# (kinds of file, pattern of the key, where the app changes it): #project/... is a page of the Project tab, the others are
# parts of a step on Models, or a page of their own
IN_THE_APP = [
    ("project", r"(data|inputs|fetch)(\..*)?", "#project/data"),
    ("project", r"skims(\..*)?", "#project/skims"),
    ("project", r"map(\..*)?", "#project/maps"),
    ("scenario", r"parts.*", "Results, Effect of each change"),
    ("scenario", r"(?!parts).*", "#scenarios"),
    ("project", r"description", "#scenarios"),
    ("project", r"method|seed|skip_failed_households", "#project/simulation"),
    ("project", r"sample", "#project/size"),
    ("project", r"options", "#project/constants"),
    ("project", r"save.*", "#project/keep"),
    ("project", r"ai_chat(\.share_simulated|\.share_surveys)?", "#project/ai"),
    ("local", r"sample|memory|cores|max_workers|chunk_mb|heartbeat", "#project/size"),
    ("local", r"options", "#project/constants"),
    ("local", r"inputs_dir", "#project/data"),
    ("local", r"skims_dir", "#project/skims"),
    ("local", r"runs_dir", "#project/keep"),
    ("constants", r"\*", "#project/constants"),
    ("package|entities", r"entities.*", "Project, Tables and columns"),
    ("project", r"coefficients.*", "Models, a coefficient"),
    ("project", r"run\.loop\.(max_iterations|until.*|keep_versions|description)", "Models, a loop"),
    ("project", r"run|run\.loop|run\.loop\.(name|steps)", "Models, Arrange"),
    ("project|package", r"steps|steps\.(with|stage)", "Models, Settings, and the run order"),
    ("model", r"with|(benefits|sample|sequence|shadow_pricing|logsum.*|files|skim_sets)(\..*)?", "Models, Settings"),
    (
        "model",
        r"model|type|unit|chooser|alternatives_from.*|reasons|allow_zero_probs|labels|not_imported",
        "Models, Settings",
    ),
    (
        "model",
        r"group|member(_model|_type|_alternatives)?|order|max_.*|interactions_.*|overflow_model|constraint|group_option.*",
        "Models, Settings",
    ),
    ("model", r"prepare\.(python|adds)", "Models, Settings"),
    (
        "project|package",
        r"steps\.(as|kind|link|like|then|spec|python|reads|writes|skims|blocks|chunk_mb|description|od_matrices.*)",
        "Models, Settings",
    ),
    (
        "model",
        r"as|kind|link|like|then|spec|python|reads|writes|skims|blocks|chunk_mb|description|classes|od_matrices.*",
        "Models, Settings",
    ),
    ("model", r"coefficients|utility|utilities", "Models, Utility"),
    ("model", r"interactions(\..*)?", "Models, Interactions"),
    ("model", r"nests", "Models, Nests"),
    ("model", r"available|availability|filter", "Models, Availability"),
    ("model", r"prepare|prepare\.derived", "Models, Prepared columns"),
    ("model", r"attributes|keys(\..*)?|od(\..*)?", "Models, Attributes"),
    ("model", r"alternatives|sets", "Models, Alternatives"),
    ("model", r"probabilities|probabilities\.(table|match)", "Models, the table of shares"),
    ("model", r"probabilities\.between", "Models, Settings"),
    (
        "calibration",
        r"(?!targets\.warn|targets\.summary\.(description|python|reads|summaries)|parameters\.link\.(where|damping)).*",
        "#calibration/NAME",
    ),
    ("estimation", r".*", "#estimation/NAME"),
    ("study", r".*", "#scenarios"),
    ("project", r"keep_aside", "#validation"),
    ("summaries", r"summaries(\.(?!python|reads|summaries).*)?", "#summary/NAME"),
    ("segments", r".*", "Results, a saved segment"),
    (
        "validation",
        r"measures(\.(?!used|widen|warn|summary\.(description|python|reads|summaries)).*)?",
        "#validation",
    ),
]
NOT = [
    ("project", r"name|extends", "shown on the page Settings files: another starter is another project"),
    ("project", r"run\.loop\.average", "there is one way so far"),
    ("project|package", r"steps\.(use|model)", "what the step is: another model is another step, by Add a step"),
    ("model", r"use", "what the step is: another model is another step, by Add a step"),
    ("local", r"max_workers_cores", "written by choicegraph tune beside max_workers: the cores it was found on"),
    (
        "package",
        r"(package|description|reads|publishes)(\..*)?",
        "for who writes a package that others use, beside its code",
    ),
    ("extension_models", r".*", "the code of an extension, which is no file of a project"),
    ("validation", r"description|run", "words for who reads the file, and what promote writes"),
    ("validation", r"measures\.(used|widen)", "written by hand: what choicegraph can't tell of the data by itself"),
]
LATER = [  # each goes from here with the pull request that gives it a place
    ("calibration", r"targets\.warn|targets\.summary\.(description|python|reads|summaries)", 729),
    ("calibration", r"parameters\.link\.(where|damping)", 729),
    ("summaries", r"summaries\.(python|reads|summaries)|targets.*", 729),
    ("parameters", r".*", 729),
    ("validation", r"measures\.(warn|summary\.(description|python|reads|summaries))", 729),
]
DATA = """
inputs: {zones: {file: land_use.csv, python: data.py:build, args: {a: 1}}}
fetch: {the zones: {files: [land_use.csv], command: make them}, the rest: {files: [b.csv], from: 'https://example.org/b.csv', sha256: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa}}
map: {zones: zones.gpkg, layer: zones}
"""
BY_ITS_PAGE = {
    "package",
    "entities",
    "model",
}  # the page of a step or of a table names each of its rows (their own tests)


def keys_of(kind: str) -> list[str]:
    """The keys of a kind of file, each once by its path. A name of the user's own and a place in a list are left out."""
    whole = schema.schema(kind)
    if kind == "constants":  # nothing but names of the user's own
        return ["*"]
    out: dict[str, None] = {}

    def walk(node: object, path: tuple[str, ...], within: frozenset[str]) -> None:
        if not isinstance(node, dict):
            return
        if "$ref" in node:
            name = node["$ref"].rpartition("/")[2]
            if name not in within:
                walk((whole.get("$defs") or whole.get("definitions") or {})[name], path, within | {name})
            return
        for key, takes in (node.get("properties") or {}).items():
            out.setdefault(".".join((*path, key)))
            walk(takes, (*path, key), within)
        for form in (*node.get("anyOf", ()), *node.get("allOf", ()), node.get("then"), node.get("else")):
            walk(form, path, within)
        for inside in (node.get("additionalProperties"), node.get("items")):
            walk(inside, path, within)

    walk(whole, (), frozenset())
    return list(out)


KEYS = [(kind, key) for kind in schema.KINDS for key in keys_of(kind)]


def places(kind: str, key: str) -> list[object]:
    return [where for kinds, keys, where in [*IN_THE_APP, *NOT, *LATER] if named(kinds, keys, kind, key)]


def named(kinds: str, keys: str, kind: str, key: str) -> bool:
    return kind in kinds.split("|") and re.fullmatch(keys, key) is not None


def test_every_key_of_every_settings_file_has_one_place_in_the_app():
    assert len(KEYS) > 450
    wrong = {f"{kind}: {key}": found for kind, key in KEYS if len(found := places(kind, key)) != 1}
    assert not wrong, "give each new key a place in the app, and then in one of the lists above"


def test_no_list_names_a_key_that_is_gone():
    for kinds, keys, where in [*IN_THE_APP, *NOT, *LATER]:
        for of in kinds.split("|"):
            assert any(named(of, keys, kind, key) for kind, key in KEYS), (of, keys, where)


def test_the_only_keys_that_the_app_does_not_change_are_these():
    left = Counter(kind for kind, key in KEYS for kinds, keys, _ in NOT if named(kinds, keys, kind, key))
    assert left == {"project": 4, "package": 8, "model": 1, "local": 1, "extension_models": 9, "validation": 4}


@pytest.fixture(scope="module")
def on_pages(tmp_path_factory) -> dict[str, list[tuple[str, tuple[str, ...]]]]:
    """Each page of the Project tab -> the (kind of file, key) of its rows, for a project that uses all it can."""
    root = copy_city(tmp_path_factory.mktemp("places") / "city")
    (root / "constants.yaml").write_text("fuel: 18.29\n", encoding="utf-8")
    with (root / "project.yaml").open("a", encoding="utf-8") as project:
        project.write(DATA)
    survey = root.parent / "survey"
    survey.mkdir()
    (survey / "project.yaml").write_text("extends: ../city\n", encoding="utf-8")
    ws = Workspace(root)

    def rows(page: str) -> Iterator[tuple[str, tuple[str, ...]]]:
        shown = settings_pages.page(ws, page)
        parts = [*shown["groups"], {"rows": shown.get("fetches", [])}, *shown.get("tables", [])]
        for row in (row for part in parts for row in part["rows"]):
            kind, path = settings.kind_of(row["file"]), tuple(row["path"])
            yield kind, path[:1] + path[2:] if path[0] in ("inputs", "fetch") else path  # a name of the user's own
        for key in {"data": ("inputs.file", "inputs.rename", "inputs.links"), "skims": ("skims",)}.get(page, ()):
            yield "project", tuple(key.split("."))  # by data_page.set_table and set_skims, which are no rows

    return {page: list(rows(page)) for page in settings_pages.PAGES}


def test_the_pages_of_the_project_tab_have_a_row_for_each_key_that_is_said_to_be_there(on_pages):
    for kinds, keys, where in IN_THE_APP:
        page = where.removeprefix("#project/")
        for kind, key in KEYS if page != where else ():
            if named(kinds, keys, kind, key):
                path = tuple(key.split("."))
                has = [at[: len(path)] == path or path[: len(at)] == at for of, at in on_pages[page] if of == kind]
                assert any(has) or key == "*" and on_pages[page], (where, kind, key)


def test_the_app_lists_a_page_for_all_that_the_server_has_pages_of():
    listed = re.findall(r'^  \["(\w+)", "', (STATIC / "project-screen.js").read_text(encoding="utf-8"), re.MULTILINE)
    assert sorted(listed) == sorted(["tables", *settings_pages.PAGES, "files", "disk", "log"])


def test_the_list_of_changes_has_a_name_for_every_page():
    assert {f"page:{name}" for name in settings_changed.PAGES.values()} <= set(change_history.GROUPS)


def test_every_key_has_a_title_which_the_rows_and_the_list_of_changes_show():
    without: dict[str, list[str]] = {}
    for kind, key in KEYS:
        path = tuple(key.split("."))
        its = [settings.schema_at(kind, path[: k + 1]).get("title") for k in range(len(path))]
        later = any(named(kinds, keys, kind, key) for kinds, keys, _ in [*NOT, *LATER])
        if kind not in ("constants", *BY_ITS_PAGE) and not later and not any(its):
            without.setdefault(kind, []).append(key)
    assert not without
