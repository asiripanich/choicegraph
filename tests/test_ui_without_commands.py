"""The app does not teach what to type: its pages name no command that one of their buttons stands for, and neither does a message of the
core that they show."""

import re

from choicegraph.ui import server
from choicegraph.ui.without_commands import in_app

# what only a terminal can do: start the app once it has stopped, and time this computer
TYPED = {"common.js": {"ui"}, "help-topics.js": {"tune"}}
SHOWN = re.compile(
    r"\bchoicegraph (ui|run|check|new|compare|explain|estimate|calibrate|find|validate|study|status|tune|promote)\b"
)


def test_the_pages_name_no_command_that_they_have_a_button_for():
    for file in server.STATIC.glob("*.js"):
        text = re.sub(r"(^|\s)// .*", "", file.read_text(encoding="utf-8"), flags=re.MULTILINE)  # without the comments
        found = set(SHOWN.findall(text))
        assert found == TYPED.get(file.name, set()), file.name


def test_a_message_of_the_core_says_what_the_page_does_and_not_what_to_type():
    for said, here in (
        ("run the base first (`choicegraph run`), then validate", "run the base first, then validate"),
        ("2 steps changed since it ran (`choicegraph status base` says which)", "2 steps changed since it ran"),
        ("calibrate modes --accept: it moved nothing", "it moved nothing"),
        ("accept that one (`choicegraph calibrate modes --accept --name b`), or calibrate again", "accept that one, or calibrate again"),
        ("run `choicegraph calibrate modes` first", "run the calibration modes first"),
        ("no fit; run `choicegraph estimate modes` first", "no fit; run the estimation modes first"),
        ("run `choicegraph estimate modes --specification other` again", "run its fit again"),
        ("`choicegraph estimate modes`, then `choicegraph estimate modes --accept`, writes it", "run the estimation modes and accept it"),
        ("is not as `choicegraph estimate` wrote it: estimate modes again, then --accept", "is not as the estimation modes wrote it: run that again, then accept it"),
        ("only this one's are read here. `choicegraph explain` has them all", "only this one's are read here"),
        ("there is no scenario toll", "there is no scenario toll"),
    ):  # fmt: skip
        assert in_app(said) == here
