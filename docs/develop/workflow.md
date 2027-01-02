# Making a change

One feature is one pull request. Run only the quick tests that touch your change while
you work; CI is the gate before merge.

```{raw} html
:file: ../_generated/showcase/dev-workflow.html
```

| Command | When |
| --- | --- |
| `uv run pytest` | while you work: the quick tier, every core |
| `uv run pytest -n 0` | one process, for pdb or a single test |
| `uv run pytest --runslow` | also Numba compiles and large examples; CI runs this |
| `uv run pytest --runbenchmark` | tests that need outside data (`CHOICEGRAPH_BENCH_DATA`) |
| `uv run pytest --browser chrome tests/test_browser.py` | the app, clicked in your Chrome (or `msedge`, `chromium`, `firefox`, `webkit`); after `uv sync --group browser` |
| `uv run ruff check .` and `uv run ruff format .` | lint and style |
| `uv run mypy` | types |

<details>
<summary>Test tiers</summary>

An unmarked test must do its setup and call in 3 seconds of CPU time, or it fails: speed it up or
mark it `slow`. `benchmark` tests need data from outside the repository, such as the
ActivitySim parity check and the memory ceiling test. Slow tests that share a module fixture
which runs a whole model are marked `xdist_group` with one name, so that one core runs them all
and the model runs once. `tests/conftest.py` explains the tiers and the groups.

</details>

<details open>
<summary>What CI checks of the app, estimation and calibration</summary>

```{raw} html
:file: ../_generated/showcase/ci-checks.html
```

The browser test fails when the page has an error of its own or asks anything of another machine. It does not check how the page
looks, nor how it works on a phone. WebKit is the engine of Safari, not Safari itself. A calibration is started from the
command line only, so no browser is part of its tests. The survey of the estimation test and the estimates it is held to are
in `tests/data/asim_estimation/`.

The nightly job fits, when code changed, the 24 models of [`examples/mtc/estimate`](../examples.md#mtcestimate). ActivitySim publishes estimates to
compare with for cars, parking and four of the destination models. The log-likelihoods of all 24 must stay as recorded in
`tests/test_example_mtc_estimation.py`: when a change moves them on purpose, change them there and in the example's README.

</details>

<details>
<summary>CI</summary>

GitHub Actions runs on GitHub's own runners: lint and the tests on Python 3.11 for every pull request, and the tests on 3.11, 3.12, 3.13 and 3.14 on `main`.
The tests run on Linux and Windows each time (`ubuntu-latest` and `windows-latest`), side by side; `main` takes 3.11 and 3.14 on Windows.
macOS (`macos-latest`) runs on `main` only, after a merge: GitHub is short of Macs, and a pull request would wait for one or fail without one.
It is one job, on Python 3.14, that also clicks through the app in WebKit. So a fault that only macOS has shows after the merge.
To test a branch on macOS first, start the run by hand (Actions > tests > Run workflow). A release needs a green macOS job on its exact commit.
For a pull request, the tests on Linux and Windows are split over two and four machines, so each job runs a part of them. `uv run pytest --runslow --part 2/4` runs the same part on yours.
The app has jobs of its own on Linux and Windows (`browser.yml`).
On a pull request the first job that fails stops the others of its workflow: lint and the tests are one workflow, the browsers another. GitHub shows a stopped job
as cancelled, which is not a pass: repair the one that failed, or press "Re-run failed jobs", which runs the stopped ones again too. On `main` every job goes on to
the end. A new push to a pull request stops the round of the one before.
`nightly.yml` fits the estimation example at night. It skips a night when nothing but documentation changed on `main` since the last
run that passed, so a failed night is run again until it passes. You can also start it by hand (Actions > nightly > Run workflow).
A pull request that changes only documentation gets the strict docs build, the lint and the tests that read the docs instead.
Before a release is uploaded to PyPI, its wheel is installed in a new environment and makes and checks a starter project.
`scripts/container_checks.sh` runs the same lint and test jobs on your own machine.

</details>

<details>
<summary>Changes that need numbers</summary>

- **Speed:** time medians of three warm runs, before and after, and report how many
  choices differ (the answer should be 0). Scripts are in `benchmarks/kernels/`.
- **Memory:** a change that stores, copies or keeps data runs `benchmarks/memory/` and
  `uv run pytest --runbenchmark tests/test_memory_held.py`, and lowers the ceilings when
  it can.
- **Against ActivitySim:** run choicegraph, ActivitySim and sharrow on the same machine
  in the same session; never compare numbers across machines.

</details>

<details>
<summary>Docs</summary>

`uv sync --group docs` (Python 3.13 or later: add `--python 3.13` if yours is older), then
`uv run sphinx-build -W --keep-going -b html docs docs/_build/html`. Pages lead with a
picture or a two-sentence summary and keep the detail in collapsed blocks like this one.

**A page answers one question.** `tests/test_docs_length.py` fails when a page shows over 2,500 words, not counting code and collapsed
blocks. Then move what fewer readers need to a page under it, with a hidden `toctree` at the end of the parent. Reference pages, which
people search and don't read through, are named in the test. **An address never changes**: where a section moves to another page, leave
`(old-heading)=` above the line that links there, so that old links still land. Where the other page has that very label, write
`<span id="old-heading"></span>` in the line instead: Sphinx refuses a label that two pages have.

**A new feature goes in three places:** its guide, a file of its own in `changes/` ([how](https://github.com/asiripanich/choicegraph/blob/main/changes/README.md)), and, when it is one of a
release's main features, a file `docs/whats-new/next-NAME.md` for [What's new](../whats-new/index.md). Nobody writes in `CHANGELOG.md`, so two pull requests never change the same lines. A section says what the feature lets a user do, plays its video
(a `clips` block with the video's name in `docs/_videos.py`), and ends with how to try it. The build stops when a video is
in that table and on no page of What's new. A new release's page goes first in the menu list at the end of `docs/whats-new/index.md`.

The page of [the no-install version](../in-your-browser.md) is made by `uv run python scripts/ui_tab/build.py` in `docs/_generated/in-your-browser`,
and the site serves it at `in-your-browser/`. `docs.yml` does that before it builds the site; a build without it is complete but for that page, whose links
then lead nowhere. It downloads ActivitySim's example data (18 MB) and the shapes of its zones (7 MB).

</details>

## Seeing a change before the merge

A pull request that changes `docs/`, `choicegraph/ui/` or `scripts/ui_tab/` gets a copy of the site of its own, with the app to try in the
browser. A few minutes after a push, the links are at the end of the description, and they name the commit they show. Only the owner's
pull requests from this repository get one. The copy is public, and nothing of it is committed.

## Making a release

```{raw} html
:file: ../_generated/showcase/release-flow.html
```

1. **Measure the release.** On the commit that becomes it, with the new version in `pyproject.toml`
   ([how, and the data it needs](https://github.com/asiripanich/choicegraph/blob/main/benchmarks/README.md#the-release-benchmark)):
   `uv run python benchmarks/release/run.py COMMIT` on the maintainer's Mac, and the same with `--four-cores` on a Linux machine of 4
   cores. It writes `docs/_benchmark.json` and puts its figures on the pages and charts, so nobody types one. Read what it leaves to you,
   and the changed pages: the words around the figures, such as how they were measured, are still yours.
2. **Open the release pull request** with those figures: the version in `pyproject.toml`, what `python scripts/changes.py release X.Y.Z` makes of `changes/`
   (the changelog and the page of What's new), and the release's description in
   `.github/release-notes/X.Y.Z.md`, a copy of `TEMPLATE.md` beside it. For a new X.Y its checks fail until [the public figures](#public-figures),
   the roadmap and the README's video are of that release. When the release holds work by others than the maintainer, its **🙏 Thanks** section
   names each of them, with what they did and their pull request.
3. **Merge it, and merge nothing else until the release is out.** The full tests, macOS too, and the browser tests run on that commit. When a
   job is red or got no machine, repair it or run it again.
4. **The draft release makes itself** once both have passed, with the notes as its description ([release draft](https://github.com/asiripanich/choicegraph/actions/workflows/release-draft.yml)).
   It never publishes.
5. **The maintainer reads the draft** on the [releases page](https://github.com/asiripanich/choicegraph/releases) **and presses Publish.** The
   upload to PyPI and the release's docs start by themselves. PyPI never takes the same version twice, so a mistake after this needs a new version.

**Something wrong in the draft?** Merge the repair. New notes change its description at once, and new code moves the draft when its tests have
passed. Don't edit it on GitHub: the next update writes over that.

(public-figures)=
<details>
<summary>The public figures</summary>

`docs/_figures.yaml` holds every time and amount of memory that the README and the main pages show, with its version, machine, draw method,
source and date. `tests/test_figures.py` holds the pages and charts to it: change a figure there and on each page that it lists.
A figure with `from:` is the release benchmark's, and `benchmarks/release/figures.py` changes it from `docs/_benchmark.json`.
After the release is tagged, `benchmarks/release/run.py vX.Y.Z --check` says whether its code is the code that was measured.

| What fails for a new release | What to do |
| --- | --- |
| a figure of choicegraph's is older | measure it again, or keep it for this release: `kept: {at: "X.Y", why: ...}` |
| the roadmap does not mark it out | mark it in `docs/roadmap.md` and `docs/_static/roadmap.svg` |
| the README's video is older | make it again, or keep it: `readme_video:` in the same file |

</details>

<details>
<summary>Which commit is released</summary>

The newest commit of `main` with the version of `pyproject.toml` on which the tests and the browser tests passed. While that version is out
already, as between two releases, the workflow does nothing. A push of only the changelog or other documentation starts no tests, so the draft stays on the
commit before it. To release such a push too, start both by hand (Actions > tests, and Actions > browser > Run workflow).

</details>

<https://cg.amarin.dev> opens the docs of `dev`, which follow `main`, until 1.0 is released. From then on it opens `stable`, the latest
release (`scripts/publish_docs.py`). The links in `README.md` name `dev` too: change `/dev/` to `/stable/` there in the release pull request of 1.0.
The list of versions at the top left of a page leads to every other one.

GitHub Pages allows a site of 1 GB. So the latest release is published once: its files are under `stable`, and the pages of
`https://cg.amarin.dev/X.Y.Z/` forward there. At the next release its folder gets the files back.

To correct the description of a release that is out, change its file, merge, and start the same workflow by hand with its version.

<details>
<summary>What the notes look like</summary>

Every release has the same headings in the same order. A section with nothing to say is left out, but for the results.

| Section | What goes in it |
| --- | --- |
| first line | one sentence: what the release gives |
| ✨ Highlights | six at most, each with its name in bold and a link to its guide |
| 🐛 Fixes | the faults a user would notice |
| ⚠️ Results that can change | which runs can give other numbers, and why; "None" and why, when none can |
| ⚡ Speed and memory | a table, only when it was measured again |
| 🚧 Known problems | the fault, and how to avoid it |
| last line | links to What's new, for a release that has a page there, and to the changelog |

Until 1.0 there are no upgrade steps. Write a paragraph or a bullet on one line, as GitHub shows every line break of a description. Link to
the release's own docs (`https://cg.amarin.dev/X.Y.Z/`), as the pages under `stable` change with the next release.
`uv run python scripts/release_notes.py check` says what is not in the layout, and `tests/test_release_notes.py` fails for it, and
for a version of the changelog with no notes.

</details>

## Figures

Every figure of these docs has the same letters and colours, and both follow the light and the dark theme. They are set in one
file, `docs/_static/style.css`: change a colour there and every page and figure changes with it.

![The colours of a figure: grey boxes and bars for what is there, violet for what to look at, violet with orange and teal for
things of equal weight, and orange to violet for less and more than a middle](../_static/figure-style.svg)

- **Grey is what is there, violet is what to look at.** In a chart of us and them, we are violet and they are grey.
- **Orange and teal** only tell things of equal weight apart, such as three scenarios.
- **Titles and names** are in Outfit, everything else in Inter, and what is typed in JetBrains Mono.
- **Write the numbers** beside the bars, so that no colour has to be read alone.

<details>
<summary>Draw one</summary>

Write an SVG in `docs/_static/` with the names of the colours, each with its light value for when the picture stands alone:
`fill="var(--cg-focus, #6d28e8)"`. A title takes `class="cg-title"` and the name of a box `class="cg-name"`. Name it in the page as any
image, `![what it shows](../_static/NAME.svg)`: the build puts it into the page, where the colours reach it. A Python script gets
them from `docs/_look.py`: `token("focus")`. For a picture in the README, which has no style sheet, `alone(svg, dark=True)` writes the
colours out.

**A label over lines or on a map** needs an outline in the colour of the page, or the lines cut through it. Draw it as two texts, the outline below and the
label on top: `over(label)` in `docs/_look.py` does it. Don't use one text with `paint-order="stroke"`. Safari draws that letter by letter, and the
outline of each letter covers a part of the one before it: "drives" looks like "dr ves" on an iPhone.

**The grid of features** in the README and on the docs' front page is drawn by `docs/_readme_grid.py`, which says at its top how to run it. Run it
after any change to it, and after a new benchmark, as one tile shows the Bay Area's run time and memory: `tests/test_docs_readme_grid.py` tells
when its pictures are older.

Look at it in both themes before you open the pull request, and check that no text runs out of its box.

</details>

<details>
<summary>Take the pictures of the app again</summary>

When a screen of the app changes, its pictures are out of date. One command takes them all: it makes the projects, runs them, opens
the app and clicks to each screen.

```console
$ scripts/data_pack.sh use DATA skims region-5k region-50k region-full
$ uv run --group browser --extra mcp --extra aequilibrae --with pillow python docs/capture_app.py DATA WORK
```

`DATA` and `WORK` are folders outside the repository. For some of the pictures, name their groups: `docs/capture_app.py DATA WORK calibration city`.
`--list` says which pictures are in each group, and `--out DIR` puts them somewhere else, so that you can look at them first. Projects that are in
`WORK` already are not run again.

What the pages show of a command is kept the same way: each `docs/capture_*.py` says at its top which pages it is for and what it needs.

**Read the page beside a new picture**: its numbers may be in the words. A new picture goes in the list of `docs/capture_app.py`, or
`tests/test_docs_pictures.py` fails.

</details>

<details>
<summary>Colour code</summary>

Name the language of a block: `yaml`, `python`, `csv`, `console` for what goes in a terminal, or `text` for no colour. In a `console` block
put `$ ` before a command: it gets its colours, what it printed stays plain, and the copy button takes the commands alone.
`docs/_highlight.py` reads the blocks, and `style.css` has their colours.

</details>
