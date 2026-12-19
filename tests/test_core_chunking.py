"""chunk_mb: model steps run their choosers in chunks that fit a memory budget, and
the choices are the same for any chunk size, because every draw is keyed by chooser."""

import math
from pathlib import Path

import polars as pl
import pytest

import choicegraph
from choicegraph.core import choice, project_decl, step_context
from choicegraph.core.decl import DEFAULT_CHUNK_MB
from choicegraph.core.project_decl import ProjectDecl
from choicegraph.spec import SpecError

CITY = Path(__file__).resolve().parent / "data" / "city"
ZONE = "alternatives_from: zones\nalternatives: [zone]\nutilities: [log(dest.jobs)]\ncoefficients: coef.csv\n"


def _project(tmp_path, chunk=None, step_chunk=None):
    """A sampled destination model then a plain mode choice, on 2,000 persons."""
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True, exist_ok=True)
    head = "packages: [travel]\ndata: data.py:build\nrun: [travel]\nlog: {reasons: all}\n"
    (tmp_path / "project.yaml").write_text(head + ("" if chunk is None else f"chunk_mb: {chunk}\n"))
    (tmp_path / "data.py").write_text(
        "import polars as pl\n\ndef build(world, **_):\n"
        "    world.add('zones', pl.DataFrame({'zone_id': [1, 2, 3, 4, 5], 'jobs': [1.0, 2.0, 3.0, 4.0, 5.0]}))\n"
        "    world.add('persons', pl.DataFrame({'person_id': list(range(1, 2001)), "
        "'age': [20 + i % 50 for i in range(2000)]}))\n"
    )
    (pkg / "entities.yaml").write_text(
        "entities:\n  zones: {key: zone_id, attrs: [jobs]}\n"
        "  persons: {key: person_id, attrs: [age], links: {work_zone: {to: zones}}}\n"
    )
    (pkg / "models" / "place.yaml").write_text(
        "model: place\nunit: persons\nsample: {size: 3, spec: place_sample.yaml}\n" + ZONE
    )
    (pkg / "models" / "place_sample.yaml").write_text("model: place_sample\nunit: persons\n" + ZONE)
    (pkg / "models" / "mode.yaml").write_text(
        "model: mode\nunit: persons\nalternatives: [walk, car]\n"
        "attributes: {walk: {walks: 1}}\nutilities: [walks * p.b_age * chooser.age]\ncoefficients: coef.csv\n"
    )
    (pkg / "models" / "coef.csv").write_text("name,value\nb_age,-0.02\n")
    own = "" if step_chunk is None else f"\n    chunk_mb: {step_chunk}"
    (pkg / "package.yaml").write_text(
        "package: travel\nsteps:\n  - model: models/place.yaml\n    link: work_zone" + own + "\n"
        "  - model: models/mode.yaml\n"
    )
    return tmp_path


def _choices(root):
    cg = choicegraph.open(root)
    cg.run("travel")
    return cg.log.frame.sort("model", "key").select("model", "key", "option", "prob", "logsum")


def _count_chunks(monkeypatch):
    seen: list[int] = []
    concat = choice._concat_results

    def counting(parts):
        seen.append(len(parts))
        return concat(parts)

    monkeypatch.setattr(choice, "_concat_results", counting)
    return seen


def test_any_chunk_size_gives_the_same_choices(tmp_path, monkeypatch):
    whole = _choices(_project(tmp_path / "whole"))
    seen = _count_chunks(monkeypatch)
    small = _choices(_project(tmp_path / "small", chunk=0.004))
    assert seen and min(seen) > 10  # both models ran in many chunks
    assert small.equals(whole)


def test_choosers_of_one_group_stay_in_one_chunk():
    df = pl.DataFrame({"tour": [1, 1, 2, 2, 2, 2, 3, 4, 4]})
    parts = [c["tour"].to_list() for c in choice._chunks(df, 3, "tour")]
    assert parts == [[1, 1], [2, 2, 2, 2], [3, 4, 4]]  # tour 2 alone is over 3 rows
    assert [c.height for c in choice._chunks(df, 1, "tour")] == [2, 4, 1, 2]
    assert [c.height for c in choice._chunks(df, 100, "tour")] == [9]
    assert [c.height for c in choice._chunks(df, 4, None)] == [4, 4, 1]


def test_row_chunks_fit_the_budget_and_keep_groups_together():
    df = pl.DataFrame({"tour": [1, 1, 2, 2, 2, 2, 3, 4, 4]})
    per_row = 2**20 / 3  # three rows fit in one MB
    with choice.chunked(1.0):
        assert [c["tour"].to_list() for c in choice.row_chunks(df, per_row, together="tour")] == [
            [1, 1],
            [2, 2, 2, 2],
            [3, 4, 4],
        ]
        assert [c.height for c in choice.row_chunks(df, per_row)] == [3, 3, 3]
    with choice.chunked(None):  # no budget: one chunk
        assert [c.height for c in choice.row_chunks(df, per_row)] == [9]


def test_a_step_that_binds_all_at_once_says_why_in_its_progress_row(tmp_path, monkeypatch):
    run = choice.run_prepared

    def all_at_once(*args, **kw):
        with choice.all_at_once("needs every person"):
            assert choice.CHUNK_MB.get() is None  # the budget is off inside
            return run(*args, **kw)

    monkeypatch.setattr(step_context, "run_prepared", all_at_once)
    cg = choicegraph.open(_project(tmp_path, chunk=0.004))
    cg.run("travel")
    steps = cg.progress.frame()
    assert steps["all_at_once"].to_list() == ["needs every person", "needs every person"]
    assert choice.ALL_AT_ONCE.get() is None  # collected around each step only


def test_any_chunk_size_gives_the_same_reasons(tmp_path):
    def run(root):
        # old is 0 for most persons, so for every person of many chunks
        mode = root / "packages" / "travel" / "models" / "mode.yaml"
        mode.write_text(
            mode.read_text().replace(
                "utilities: [walks * p.b_age * chooser.age]",
                "utilities: [walks * p.b_age * chooser.age, walks * p.b_old * (chooser.age > 68)]",
            )
        )
        coef = mode.with_name("coef.csv")
        coef.write_text(coef.read_text() + "b_old,-1\n")
        cg = choicegraph.open(root)
        cg.run("travel")
        return cg.log

    whole, small = run(_project(tmp_path / "whole")), run(_project(tmp_path / "small", chunk=0.004))
    order = ["model", "key", "option", "term"]
    assert small.reasons.sort(order).equals(whole.reasons.sort(order))
    old = whole.reasons.filter(model="mode", term="b_old")
    assert 0 < old.height <= 40  # only the persons it moves have a row
    terms = whole.where(model="mode").explain().terms
    assert terms.filter(term="b_old")["mean"].item() == pytest.approx(old["value"].sum() / 2000)  # over every person


def test_reasons_tell_the_size_term_from_the_sample_correction(tmp_path):
    cg = choicegraph.open(_project(tmp_path, chunk=0.004))
    cg.run("travel")
    why = cg.log.reasons.filter(model="place").pivot("term", index=["key", "option"], values="value")
    assert set(why.columns) == {"key", "option", "log(dest.jobs)", "sample_correction"}
    # log(dest.jobs) at the chosen zone, less its mean over the (at most 3) zones drawn
    assert why["log(dest.jobs)"].abs().max() < math.log(5) and why["log(dest.jobs)"].std() > 0.1


@pytest.mark.filterwarnings("ignore:divide by zero")
def test_reasons_leave_out_unavailable_alternatives_and_count_choosers_with_one(tmp_path, monkeypatch):
    # walk divides by zero at age 20, where it is unavailable, so those choosers have car only
    root = _project(tmp_path)
    (root / "data.py").write_text((root / "data.py").read_text().replace("2001", "101").replace("2000", "100"))
    (root / "packages" / "travel" / "models" / "mode.yaml").write_text(
        "model: mode\nunit: persons\nalternatives: [walk, car]\n"
        "attributes: {walk: {walks: 1}}\nutilities: [walks * p.b_age * (60 / (chooser.age - 20)), walks * log(chooser.age - 20)]\n"
        "availability: {walk: chooser.age > 20}\ncoefficients: coef.csv\n"
    )
    cg = choicegraph.open(root)
    cg.run("travel")
    why = cg.log.reasons.filter(model="mode")
    assert why["value"].is_finite().all() and why["value"].abs().max() > 0
    assert set(why["term"]) == {"b_age", "walks * log(chooser.age - 20)"}
    assert (why.filter(pl.col("key") % 50 == 1)["value"] == 0).all()

    # a chunk whose choosers all have one alternative still counts as explained
    (root / "project.yaml").write_text((root / "project.yaml").read_text() + "chunk_mb: 0.00001\n")
    seen = _count_chunks(monkeypatch)
    small = choicegraph.open(root)
    small.run("travel")
    assert max(seen) == 100  # one chooser each
    assert "reasons were kept" not in small.log.where(model="mode").explain().text


def test_a_steps_own_budget_wins_and_null_turns_chunking_off(tmp_path, monkeypatch):
    seen = _count_chunks(monkeypatch)
    _choices(_project(tmp_path / "off", chunk=0.004, step_chunk="null"))
    assert len(seen) == 1  # only mode chunked; place ran whole
    seen.clear()
    _choices(_project(tmp_path / "own", step_chunk=0.004))
    assert len(seen) == 1  # only place chunked; mode has no budget


def test_steps_have_a_budget_unless_the_project_turns_it_off(tmp_path, monkeypatch):
    seen = _count_chunks(monkeypatch)
    monkeypatch.setattr(project_decl, "DEFAULT_CHUNK_MB", 0.004)
    _choices(_project(tmp_path / "default"))
    assert len(seen) == 2 and min(seen) > 10
    seen.clear()
    _choices(_project(tmp_path / "off", chunk="null"))
    assert seen == []


def test_a_budget_above_the_choosers_runs_one_chunk(tmp_path, monkeypatch):
    seen = _count_chunks(monkeypatch)
    _choices(_project(tmp_path, chunk=1000))
    assert seen == []


@pytest.mark.parametrize("bad", ["0", "-5", "lots", "true"])
def test_chunk_mb_is_a_number_above_zero(tmp_path, bad):
    root = _project(tmp_path, chunk=bad)
    with pytest.raises(SpecError, match="chunk_mb: is a memory budget in megabytes"):
        ProjectDecl.load(root)


def test_chunk_mb_is_for_model_steps(tmp_path):
    root = _project(tmp_path)
    (root / "packages" / "travel" / "package.yaml").write_text(
        "package: travel\nsteps:\n  - python: steps.go\n    reads: []\n    writes: []\n    chunk_mb: 10\n"
    )
    with pytest.raises(SpecError, match="chunk_mb: is for model steps"):
        ProjectDecl.load(root).declarations()


def test_chunk_mb_is_read_from_project_yaml(tmp_path):
    assert ProjectDecl.load(_project(tmp_path, chunk=250)).chunk_mb == 250.0
    assert ProjectDecl.load(_project(tmp_path / "off", chunk="null")).chunk_mb is None
    assert ProjectDecl.load(_project(tmp_path / "default")).chunk_mb == DEFAULT_CHUNK_MB


def test_urban_city_chunked_matches_whole():
    def run(mb):
        cg = choicegraph.open(CITY, households=300, firms=200)
        with choice.chunked(mb):
            cg.simulate()
        return cg.log.frame.sort("model", "key").select(pl.exclude("^_.*$"))

    assert run(0.005).equals(run(None))


def _housing(root, chunk, priced=True, households=600):
    from citydata import copy_city

    copy_city(root, "travel", "housing")
    spec = root / "packages" / "housing" / "models" / "residential_location.yaml"
    if not priced:
        spec.write_text(
            "\n".join(l for l in spec.read_text().splitlines() if not l.startswith("shadow_pricing:")) + "\n"
        )
    (root / "project.yaml").write_text((root / "project.yaml").read_text() + f"chunk_mb: {chunk}\n")
    cg = choicegraph.open(root, households=households)
    cg.simulate()
    log = cg.log.frame.filter(pl.col("model") == "residential_location").sort("key")
    return cg, log.select("key", "option", "prob", "logsum")


def test_a_choice_among_entities_runs_in_chunks_with_the_same_choices(tmp_path, monkeypatch):
    # 200 households keep it well inside the quick-suite limit on a slow CI machine, and still give many chunks
    _, whole = _housing(tmp_path / "whole", "null", priced=False, households=200)
    seen = _count_chunks(monkeypatch)
    _, small = _housing(tmp_path / "small", 0.004, priced=False, households=200)
    assert seen and max(seen) > 3 and whole.height > 0
    assert small.equals(whole)


def test_shadow_pricing_among_entities_binds_every_chooser_and_says_why(tmp_path):
    cg, _ = _housing(tmp_path / "city", 0.004, households=200)  # 600 came within a second of the limit on CI
    steps = cg.progress.frame().filter(pl.col("name") == "residential_location")
    assert steps["all_at_once"].to_list() == ["shadow pricing needs every chooser's utilities"]


class _FakeBound:
    """A bound model holding per-chooser term arrays, as NumPy-computed models do."""

    J = 2

    def __init__(self, n, terms):
        import numpy as np

        # a per-chooser term and a constant, both broadcast to n choosers like the engine does
        self._cache = {f"t{i}": np.arange(n, dtype=float) for i in range(terms)}
        self._cache["const"] = np.broadcast_to(np.float64(1.0), (n,))


class _FakeCompiled:
    def __init__(self, terms):
        self.terms = terms

    def bind(self, ctx, choosers, **_):
        return _FakeBound(choosers.height, self.terms)


def test_chunk_rows_counts_per_chooser_terms_and_falls_as_terms_are_added():
    people = pl.DataFrame({"x": list(range(10))})
    rows = [choice.chunk_rows(_FakeCompiled(t), None, people, 1.0) for t in (1, 10, 100)]
    assert rows[0] > rows[1] > rows[2]
    assert choice.chunk_rows(_FakeCompiled(10), None, people.head(1), 1.0) >= 1  # one chooser alone still works
