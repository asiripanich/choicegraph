"""A message of the core as the app says it. The core also speaks to people who type, so some messages name the command that goes on
from there: here a button of the same page does that, so the message names what it starts. One that only a terminal can do stays as it is."""

import re

_NAME = r"[^\s`)]+"
_SAID = tuple(
    (re.compile(said), here)
    for said, here in (
        (rf"^(?:calibrate|estimate) {_NAME} --accept: ", ""),
        (r" \(`?choicegraph (?:run|calibrate|status)\b[^)]*\)", ""),
        (r"\. `choicegraph explain` has them all", ""),
        (
            rf"`choicegraph estimate ({_NAME})`, then `choicegraph estimate \1 --accept`, writes it",
            r"run the estimation \1 and accept it",
        ),
        (
            rf"as `choicegraph estimate` wrote it: estimate ({_NAME}) again, then --accept",
            r"as the estimation \1 wrote it: run that again, then accept it",
        ),
        (rf"`choicegraph estimate {_NAME} --specification {_NAME}`", "its fit"),
        (rf"`choicegraph (calibrat|estimat)e ({_NAME})`", r"the \1ion \2"),
    )
)


def in_app(message: str) -> str:
    for said, here in _SAID:
        message = said.sub(here, message)
    return message
