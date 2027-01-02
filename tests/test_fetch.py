"""`choicegraph fetch`: the files of a project from the address and checksum in its project.yaml (core.settings.download)."""

import hashlib
import io
import sys
import tarfile
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from choicegraph.cli import main
from choicegraph.core.check.graph import describe
from choicegraph.core.settings import download
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace
from getting_app import ask, begin, ended
from projects import write_project

ZONES = b"zone_id,area\n1,2.5\n"


class _Site(BaseHTTPRequestHandler):
    def do_GET(self):
        site, body = self.server, self.server.files.get(self.path)
        asked = self.headers.get("Range")
        site.asked.append(asked)
        if body is None:
            return self.send_error(404)
        start = int(asked.removeprefix("bytes=").rstrip("-")) if asked else 0
        if start >= len(body):
            return self.send_error(416)
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(body) - start))
        self.end_headers()
        cut = site.cuts.pop(0) if site.cuts else None  # it hangs up after so many bytes
        self.wfile.write(body[start:cut])

    def log_message(self, *args):
        pass


@pytest.fixture
def site(monkeypatch):
    monkeypatch.setattr(download, "WAITS", (0, 0))
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    server.files, server.cuts, server.asked = {}, [], []
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def tar(**files):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        for name, body in files.items():
            about = tarfile.TarInfo(name.replace("__", "/").replace("_csv", ".csv"))
            about.size = len(body)
            t.addfile(about, io.BytesIO(body))
    return out.getvalue()


def project(root, site, body, name="data-1.tar.gz", more="", sha=None):
    """A project that lacks its zones, which are in `body` on the site."""
    site.files[f"/{name}"] = body
    if not root.exists():
        step = "  - {python: steps.nothing, reads: [zones.area], writes: [log]}\n"
        entities = "entities:\n  zones: {key: zone_id, attrs: [area]}\n"
        write_project(root, "", entities, step, code="def nothing(step):\n    pass\n")
    (root / "project.yaml").write_text(
        "run: [travel]\ninputs: {zones: {file: zones}}\nfetch:\n  the zones:\n    files: [zones]\n"
        f"    from: http://127.0.0.1:{site.server_port}/{name}\n"
        f"    sha256: {sha or hashlib.sha256(body).hexdigest()}\n{more}",
        encoding="utf-8",
    )
    return root


def names(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def test_it_brings_what_a_run_lacks_and_nothing_twice(tmp_path, site, capsys):
    root = project(tmp_path / "my project", site, tar(zones_csv=ZONES, more__notes=b"hello"))
    (one,) = describe(root).to_get
    assert one.command.endswith("my project' --only 'the zones'") and " -m choicegraph fetch " in one.command
    assert main(["fetch", str(root)]) == 0
    assert names(root / "inputs") == [".fetched.json", "more/notes", "zones.csv"]
    assert (root / "inputs/zones.csv").read_bytes() == ZONES
    assert "got the zones: 2 files" in capsys.readouterr().out
    assert describe(root).to_get == []
    assert main(["fetch", str(root)]) == 0 and main(["fetch", str(root), "--only", "the zones"]) == 0
    assert len(site.asked) == 1


def test_a_download_that_breaks_off_goes_on_where_it_stopped(tmp_path, site, capsys):
    root = project(tmp_path / "p", site, body := tar(zones_csv=ZONES))
    site.cuts = [40]
    assert main(["fetch", str(root)]) == 0
    assert site.asked == [None, "bytes=40-"]
    (root / "inputs/zones.csv").unlink()
    site.cuts = [40, 50, 60]
    assert main(["fetch", str(root)]) == 2
    assert "goes on where it stopped" in capsys.readouterr().err
    assert len(body) > 60 and any(name.endswith(".part") for name in names(root / "inputs"))
    assert main(["fetch", str(root)]) == 0
    assert site.asked[-1] == "bytes=60-" and names(root / "inputs") == [".fetched.json", "zones.csv"]


def test_another_file_than_the_one_named_changes_nothing(tmp_path, site, capsys):
    root = project(tmp_path / "p", site, tar(zones_csv=ZONES), sha="a" * 64)
    assert main(["fetch", str(root)]) == 2
    said = capsys.readouterr().err
    assert "a" * 64 in said and hashlib.sha256(site.files["/data-1.tar.gz"]).hexdigest() in said
    assert names(root / "inputs") == []
    project(root, site, b"no archive at all")
    assert main(["fetch", str(root)]) == 2 and "can't be unpacked" in capsys.readouterr().err
    project(root, site, tar(others_csv=ZONES))
    assert main(["fetch", str(root)]) == 2 and "does not hold zones" in capsys.readouterr().err
    site.files.clear()
    (root / "inputs/others.csv").unlink()
    assert main(["fetch", str(root)]) == 2 and "answers 404" in capsys.readouterr().err


def test_no_file_of_an_archive_leaves_the_folder(tmp_path, site):
    root = project(tmp_path / "p", site, tar(zones_csv=ZONES, **{"..__..__out.txt": b"x"}))
    assert main(["fetch", str(root)]) == 2
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("zones.csv", ZONES)
        z.writestr("../../out.txt", "x")
    project(root, site, out.getvalue(), "data-1.zip")
    main(["fetch", str(root)])
    assert not list(tmp_path.glob("out.txt")) and not list(tmp_path.parent.glob("out.txt"))


def test_only_files_of_data_come_to_a_folder_outside_the_project(tmp_path, site, capsys):
    body = tar(zones_csv=ZONES, more__notes=b"hello", **{"run.sh": b"x", ".hidden": b"x", ".more__a_csv": b"x"})
    root = project(tmp_path / "home/p", site, body, more="    to: '{here}/..'\n")
    assert main(["fetch", str(root), "--only", "the zones"]) == 0
    assert (
        "left out, as only data files are brought: .hidden, .more/a.csv, more/notes, run.sh" in capsys.readouterr().out
    )
    assert sorted(p.name for p in root.parent.iterdir()) == [".fetched.json", "p", "zones.csv"]
    project(root, site, body)  # in the project's own folder: all but the hidden ones
    assert main(["fetch", str(root)]) == 0
    assert names(root / "inputs") == [".fetched.json", "more/notes", "run.sh", "zones.csv"]


@pytest.mark.skipif(sys.platform == "win32", reason="a link needs a right that few users of Windows have")
def test_links_lead_no_file_out_of_the_folder(tmp_path, site):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        about = tarfile.TarInfo("zones.csv")
        about.size = len(ZONES)
        t.addfile(about, io.BytesIO(ZONES))
        link = tarfile.TarInfo("other.csv")
        link.type, link.linkname = tarfile.SYMTYPE, "zones.csv"
        t.addfile(link)
    body = out.getvalue()
    root = project(tmp_path / "p", site, body)
    (root / "inputs").mkdir(exist_ok=True)
    for name in (".fetched.json", f".{hashlib.sha256(body).hexdigest()[:16]}.part"):
        (root / "inputs" / name).symlink_to(tmp_path / f"outside{name}")
    assert main(["fetch", str(root)]) == 0
    assert names(root / "inputs") == [".fetched.json", "zones.csv"] and not list(tmp_path.glob("outside*"))


def test_the_name_in_an_address_leads_nowhere_else(tmp_path, site):
    root = project(tmp_path / "p", site, ZONES, "..%2F..%2Fzones.csv")
    main(["fetch", str(root), "--only", "the zones"])
    assert (root / "inputs/zones.csv").exists() and not list(tmp_path.glob("zones.csv"))


def test_files_of_an_older_archive_are_noted_and_replaced_only_when_asked(tmp_path, site, capsys):
    root = project(tmp_path / "p", site, tar(zones_csv=ZONES))
    main(["fetch", str(root)])
    assert not [n for n in describe(root).notes if "another version" in n]
    project(root, site, tar(zones_csv=b"zone_id,area\n1,9\n"), "data-2.tar.gz")
    (note,) = [n for n in describe(root).notes if "another version" in n]
    assert note.endswith("--again")
    assert main(["fetch", str(root)]) == 0 and (root / "inputs/zones.csv").read_bytes() == ZONES
    assert main(["fetch", str(root), "--again"]) == 0
    assert (root / "inputs/zones.csv").read_bytes().endswith(b"1,9\n")
    assert not [n for n in describe(root).notes if "another version" in n]


def test_one_plain_file_another_folder_and_an_archive_that_is_here(tmp_path, site):
    root = project(tmp_path / "p", site, ZONES, "zones.csv", more="    to: '{here}/shared'\n")
    assert main(["fetch", str(root), "--only", "the zones"]) == 0
    assert (root / "shared/zones.csv").read_bytes() == ZONES
    here = tmp_path / "mine.tar.gz"
    here.write_bytes(tar(zones_csv=ZONES))
    project(root, site, here.read_bytes())
    asked = len(site.asked)
    assert (
        main(["fetch", str(root), "--only", "the zones", "--file", str(here), "--inputs-dir", str(tmp_path / "i")]) == 0
    )
    assert (tmp_path / "i/zones.csv").exists() and len(site.asked) == asked


def test_a_command_of_the_project_is_shown_and_not_run(tmp_path, site, capsys):
    root = project(tmp_path / "p", site, b"")
    text = "run: [travel]\ninputs: {zones: {file: zones}}\nfetch: {the zones: {files: [zones], command: 'touch {here}/ran'}}\n"
    (root / "project.yaml").write_text(text, encoding="utf-8")
    assert main(["fetch", str(root)]) == 1
    assert "touch " in capsys.readouterr().out and not (root / "ran").exists()


@pytest.mark.parametrize(
    ("entry", "says"),
    [
        ("{files: [zones]}", "give command:, or from:"),
        ("{files: [zones], command: x, from: 'https://example.org/a.zip'}", "and not both"),
        ("{files: [zones], from: 'https://example.org/a.zip'}", "needs sha256:"),
        ("{files: [zones], command: x, to: '{here}'}", "goes with from:"),
    ],
)
def test_an_entry_that_is_not_whole_is_refused(tmp_path, site, capsys, entry, says):
    root = project(tmp_path / "p", site, b"")
    (root / "project.yaml").write_text(f"run: [travel]\nfetch: {{the zones: {entry}}}\n", encoding="utf-8")
    assert main(["fetch", str(root)]) == 2 and says in capsys.readouterr().err


def test_the_app_gets_them_with_the_same_button(tmp_path, site):
    app = Answers(Workspace(project(tmp_path / "my project", site, tar(zones_csv=ZONES))))
    assert begin(app)["status"] == "running"
    now = ended(app)
    assert (now["status"], now["lacking"], now["left"]) == ("finished", [], []), now["lines"]
    assert now["size"] == len(ZONES) and ask(app, "project")["to_get"] == []


COPY = "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text('a\\n', encoding='utf-8')\n"


def test_all_of_it_and_the_projects_own_commands_when_asked(tmp_path, site, capsys):
    notes = "  the notes:\n    files: [notes.csv]\n    command: '{python} {here}/copy.py {inputs}/notes.csv'\n"
    root = project(tmp_path / "my project", site, tar(zones_csv=ZONES), more=notes)
    (root / "copy.py").write_text(COPY, encoding="utf-8")
    assert main(["fetch", str(root)]) == 0 and not (root / "inputs/notes.csv").exists()  # no run needs the notes
    assert main(["fetch", str(root), "--all"]) == 1 and "Run it if you trust" in capsys.readouterr().out
    assert main(["fetch", str(root), "--all", "--run"]) == 0 and (root / "inputs/notes.csv").is_file()
    assert main(["fetch", str(root), "--all", "--run"]) == 0 and "every file is there" in capsys.readouterr().out
    (root / "inputs/notes.csv").unlink()
    (root / "copy.py").write_text("raise SystemExit(3)\n", encoding="utf-8")
    assert main(["fetch", str(root), "--all", "--run"]) == 2 and "ended with code 3" in capsys.readouterr().err


def test_the_app_brings_all_of_a_new_project(tmp_path, site):
    notes = "  the notes:\n    files: [notes.csv]\n    command: '{python} {here}/copy.py {inputs}/notes.csv'\n"
    root = project(tmp_path / "my project", site, tar(zones_csv=ZONES), more=notes)
    (root / "copy.py").write_text(COPY, encoding="utf-8")
    app = Answers(Workspace(root))
    app.workspace.getting.start_all(app.workspace)
    now = ended(app)
    assert (now["status"], now["name"], now["all"], now["lacking"]) == ("finished", "the data", True, [])
    assert (root / "inputs/notes.csv").is_file() and ask(app, "project")["to_get"] == []
    app.workspace.getting.start_all(app.workspace)  # everything is there: nothing starts
    assert ask(app)["seconds"] == now["seconds"]
