"""Every model spec shown in the docs loads with the real loader."""

import re
from pathlib import Path

import pytest
import yaml

from choicegraph.core.choices.entity_choice import parse_entity_choice
from choicegraph.errors import SpecError
from choicegraph.extensions.activitysim.joint_spec import parse_joint_spec
from choicegraph.spec import parse_spec

DOCS = Path(__file__).resolve().parent.parent / "docs"
FENCE = re.compile(r"^```ya?ml\n(.*?)^```", re.S | re.M)


def _examples():
    for path in sorted(DOCS.rglob("*.md")):
        if {"_build", "_generated"} & set(path.parts):
            continue
        text = path.read_text(encoding="utf-8")
        for match in FENCE.finditer(text):
            raw = yaml.safe_load(match.group(1))
            if isinstance(raw, dict) and "model" in raw:
                line = text[: match.start()].count("\n") + 1
                yield pytest.param(path, raw, id=f"{path.relative_to(DOCS)}:{line}")


@pytest.mark.parametrize(("path", "raw"), list(_examples()))
def test_docs_spec_loads(path: Path, raw: dict) -> None:
    if raw.get("type") == "activitysim.joint":
        parse_joint_spec(raw)
    elif "chooser" in raw:
        parse_entity_choice(raw)
    else:
        try:
            parse_spec(raw, find=lambda name: path.parent / name)
        except SpecError as error:
            # the CSV of a probabilities: table is not beside the docs page
            if not ("probabilities.table" in str(error) and str(error).endswith("not found")):
                raise


def test_docs_have_examples() -> None:
    assert len(list(_examples())) >= 10
