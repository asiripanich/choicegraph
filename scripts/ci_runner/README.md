# Self-hosted CI runner in Docker

> **Not used by CI now.** `tests.yml` and `docs-check.yml` run on `ubuntu-latest`, because a
> pull request from a fork runs them and fork code must not run on this machine. These files
> stay for a private repository whose owner wants to use their own hardware; to use them again,
> set `runs-on: [self-hosted, linux, choicegraph]` in both workflows and read the settings
> below first.

Runs the jobs of `.github/workflows/tests.yml` on your own machine, so they use no
GitHub Actions minutes. Each job gets a fresh Linux container (an *ephemeral* runner):
it registers, takes one job, deregisters and is deleted. uv's download cache, its Python
builds and choicegraph's compiled Numba kernels live in Docker volumes and survive, so a
job after the first starts quickly and does not compile the kernels again.

`scripts/container_checks.sh` is the other tool: it runs the same checks by hand, when
no runner is up.

## One-time setup

1. **Docker.** Install Docker Desktop. In Settings > Resources give it a number of CPUs
   that `RUNNERS` divides (8 for `RUNNERS=4`, 2 CPUs each) and 12 GB of memory. One test
   job peaks at about 1 GB, so memory is not the limit; CPUs are. `start.sh` says when
   some would stay unused or be shared.
2. **The GitHub CLI, signed in.** `gh auth status` must show your login with access to
   the repository. That is all: no new token. `start.sh` uses the login on your machine
   to ask GitHub for a one-hour *registration token* for every container and pipes it
   into the container's standard input. The container never sees your login, so it is
   not in `docker inspect`, in any environment or in reach of a job.
3. **Two repository settings, checked once** (Settings > Actions > General, and
   Settings > Collaborators):
   - "Run workflows from fork pull requests" is **off**.
   - Only you can push.

   Anyone who can push a branch can change the workflow and run code in a container
   on your Mac. The container limits what that code can do (below), but these two
   settings are what keeps strangers out.

### If you want a narrower token than your `gh` login

Create a fine-grained token for `asiripanich/choicegraph` only, with **Administration:
Read and write** and a short expiry. Keep it in the Keychain, and pass it for the one
command; don't `export` it, so no other program and no shell history holds it:

```bash
security add-generic-password -s choicegraph-ci -a "$USER" -w     # asks for the token
ACCESS_TOKEN=$(security find-generic-password -s choicegraph-ci -w) caffeinate -i scripts/ci_runner/start.sh
```

## Start and stop

```bash
cd ~/GitHub/asiripanich/choicegraph
git checkout main && git pull            # the workflow with the new `runs-on` labels
caffeinate -i scripts/ci_runner/start.sh # keeps the Mac awake while it runs
```

`start.sh` builds the image, then runs `RUNNERS` containers, each starting a new one after
each job. Ctrl-C (or closing the terminal) stops it and removes its containers; run
`docker ps` to confirm that none is left. A runner that was killed with `kill -9`
can leave one container, which would serve one more job: remove it with `docker rm -f`.

Settings, all optional:

| Variable | Default | Meaning |
| --- | --- | --- |
| `RUNNERS` | `1` | How many containers at once. Each gets an equal share of Docker's CPUs and its pytest uses only that share, so jobs don't slow each other down. `4` is fine: the quick tests' limit counts CPU time (PR 254), so a busy machine no longer trips it. |
| `RUNNER_CPUS` | Docker's CPUs divided by `RUNNERS` | CPUs per container, a whole number. |
| `RUNNER_MEMORY` | none | Memory limit per container, such as `8g`. |
| `REPO` | `asiripanich/choicegraph` | Which repository to serve. |
| `RUNNER_LABELS` | `choicegraph` | Extra labels; the workflow asks for `self-hosted`, `linux`, `choicegraph`. |
| `ACCESS_TOKEN` | none | A narrower token than `gh`'s login, as above. |

A runner shows up in the repository's Settings > Actions > Runners while it waits or
works, and disappears when its job ends.

## What the container can and can't do

- It runs as an unprivileged user with no Linux capabilities, no way to gain any, no
  `sudo`, a process limit, and no Docker socket or folder of your Mac. On a Mac it also
  sits inside Docker Desktop's Linux VM.
- It is **not isolated from the network**: a job can reach the internet, your home
  network and any service on the Mac that listens on `host.docker.internal`.
- The four volumes (`choicegraph-ci-uv`, `choicegraph-ci-uv-python`,
  `choicegraph-ci-kernels`, `choicegraph-ci-testmon`) are shared by every job and every runner. The second holds
  the Python interpreters that the next job runs and the third the machine code that
  Numba loads, so a job that wrote to them could affect later jobs; remove them with
  `docker volume rm choicegraph-ci-uv choicegraph-ci-uv-python choicegraph-ci-kernels choicegraph-ci-testmon`
  if you doubt them (the next jobs are slow once, to fill them again). If you started
  an earlier version of this runner, remove them anyway: they were created owned by root.

## The kernel cache

choicegraph compiles its Numba kernels once and keeps them in `CHOICEGRAPH_CACHE` (see
`choicegraph/_cache.py`). The image sets that to a folder that the
`choicegraph-ci-kernels` volume covers, so every job starts with the kernels that earlier
jobs compiled, on any branch. This is safe to share between runners that work at once:
Numba writes its cache files whole and keys a kernel on a hash of its own file's text, and
choicegraph takes a file lock (`kernels/<name>.lock`) while it compiles a generated kernel,
so two jobs that need the same one compile it one after the other. The volume stays small
(the kernels of one version, plus those of recently run branches), and choicegraph removes
generated kernels that nobody has loaded for 30 days. The first job after the volume
is made compiles everything and is as slow as before. `tests.yml` no longer uses
`actions/cache` for this; when the jobs go back to GitHub's runners, put it back (a
comment in `tests.yml` says how).
- The Dockerfile pins the runner version and checks its SHA-256; `tests.yml` pins the
  actions to commit SHAs and gives the job a read-only `GITHUB_TOKEN`.

## The test record

A pull request runs only the tests its change affects (pytest-testmon). What it compares with, main's
*record*, is one SQLite file in the `choicegraph-ci-testmon` volume (`CHOICEGRAPH_TESTMON`, set in the image),
written by the test job of a push to main when every test passes (that run is traced, about 400 s on the
4 CPUs of the cloud instead of 220 s) and only read by pull requests. Until the first such run after the
volume is made, every pull request runs every test. If the volume is removed, or `start.sh` is an older copy
that does not mount it, pull requests fall back to every test: nothing fails. Which changes force a full run,
and why, is in `scripts/ci_tests.py`; **restart `start.sh` after merging so the image gets the folder and
`start.sh` mounts the volume.** A failing push to main leaves the old record in place.

## What to know

- **Run one `start.sh`.** The CPU share is worked out for that one script. Two copies in
  two terminals would each hand out all the CPUs, and the quick tests (3 s CPU-time limit) would
  fail from the load. For more jobs at once, use `RUNNERS=N` in one terminal.
- **Jobs wait while the runner is off.** When the Mac sleeps, Docker is stopped or
  `start.sh` isn't running, pull requests show their checks as "queued". Nothing fails;
  start the runner and they run. `caffeinate -i` stops idle sleep, but not a closed lid
  on battery.
- **Architecture.** On an Apple Silicon Mac the containers are `arm64`, like the
  machine; GitHub's own runners are `x86_64`. Emulating x86_64
  (`DOCKER_DEFAULT_PLATFORM=linux/amd64`, with the x64 SHA-256) works but is several
  times slower.
- **A wrong or expired login** makes `start.sh` stop at once with GitHub's message.
- **Before this repository goes public,** stop the runner and set `runs-on` back to
  `ubuntu-latest` (a stranger's pull request would otherwise run on your machine).
- **Going back when minutes return** (the quota resets on 1 January): put
  `runs-on: ubuntu-latest` and `enable-cache: true` back in `tests.yml` and stop the
  runner.
- **Runner updates.** The version is pinned in the `Dockerfile` (`RUNNER_VERSION` and
  its two SHA-256 values, from <https://github.com/actions/runner/releases>). GitHub
  refuses runners that are too old, so bump all three when a job says so.

## Trying it before relying on it

1. Start the runner as above and wait for "Listening for Jobs" in its output.
2. In the repository, open Actions > tests > Run workflow (the workflow has
   `workflow_dispatch`), and pick the branch with this change.
3. If a job never starts, check that the runner is listed under Settings > Actions >
   Runners with the labels `self-hosted`, `Linux` and `choicegraph`.
