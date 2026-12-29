"""The labels of the figures in the docs are whole in every browser."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_no_figure_outlines_its_labels_with_paint_order() -> None:
    """Safari draws such a label letter by letter, and the outline of each letter cuts the one before it."""
    figures = [
        p for p in (ROOT / "docs").rglob("*") if p.suffix in {".svg", ".css", ".html"} and "_build" not in p.parts
    ]
    cut = [str(p.relative_to(ROOT)) for p in figures if "paint-order" in p.read_text(encoding="utf-8")]
    assert figures, "no figures found"
    assert not cut, f"draw these labels with `over()` of docs/_look.py: {cut}"
