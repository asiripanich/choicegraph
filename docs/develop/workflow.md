# Making a change

One feature is one pull request. Run only the quick tests that touch your change while
you work; CI is the gate before merge.

```text
 branch from main  -->  quick tests  -->  pull request  -->  CI on the self-hosted runner  -->  merged by the owner
                        uv run pytest                        lint (3.11), tests (3.11, 3.12)
```

| Command | When |
| --- | --- |
| `uv run pytest` | while you work: the quick tier, every core |
| `uv run pytest -n 0` | one process, for pdb or a single test |
| `uv run pytest --runslow` | also Numba compiles and large examples; CI runs this |
| `uv run pytest --runbenchmark` | tests that need outside data (`CHOICEGRAPH_BENCH_DATA`) |
| `uv run ruff check .` and `uv run ruff format .` | lint and style |
| `uv run mypy` | types |

<details>
<summary>Test tiers</summary>

An unmarked test must finish its setup and call in 2 seconds, or it fails: speed it up or
mark it `slow`. `benchmark` tests need data from outside the repository, such as the
ActivitySim parity check and the memory ceiling test. `tests/conftest.py` explains the
tiers.

</details>

<details>
<summary>CI</summary>

GitHub Actions runs on a self-hosted, throwaway Docker runner (`scripts/ci_runner/`), so
jobs wait in the queue while that runner is off. `scripts/container_checks.sh` runs the
same lint and test jobs on a machine without the runner.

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

`uv sync --group docs`, then
`uv run sphinx-build -W --keep-going -b html docs docs/_build/html`. Pages lead with a
picture or a two-sentence summary and keep the detail in collapsed blocks like this one.
Diagrams are SVG files in `docs/_static/`, drawn with the classes in `showcase.css` so
they follow the light and dark themes.

</details>
