"""The coloured output of a command as HTML, for docs/capture_mtc_loop.py: the colours of a terminal become classes whose
colours docs/_static/showcase.css sets, so they follow the light and the dark theme."""

from __future__ import annotations

from html import escape

from choicegraph.core.reporting.colour import STYLES


def coloured(printed: str) -> str:
    """What a command printed with FORCE_COLOR set, as a console block of a page."""
    from rich.style import Style
    from rich.text import Text

    read = lambda ansi: str(Text.from_ansi(ansi).spans[0].style)
    names = {read(Style.parse(style).render("x")): name for name, style in STYLES.items()}
    lines = []
    for line in printed.rstrip().splitlines():
        text, out, at = Text.from_ansi(line), [], 0
        for span in text.spans:
            piece = escape(text.plain[span.start : span.end])
            out += [escape(text.plain[at : span.start]), f'<span class="cg-t-{names[str(span.style)]}">{piece}</span>']
            at = span.end
        if line.startswith("$ "):
            lines.append(f'<span class="cg-t-command">{escape(text.plain)}</span>')
        else:
            lines.append("".join([*out, escape(text.plain[at:])]))
    body = "\n".join(lines)
    return f'<div class="highlight-console notranslate cg-terminal"><div class="highlight"><pre>{body}\n</pre></div></div>\n'
