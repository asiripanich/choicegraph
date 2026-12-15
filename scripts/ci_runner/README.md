# Self-hosted CI runner in Docker

Runs the jobs of `.github/workflows/tests.yml` on your own machine, so they use no
GitHub Actions minutes. Each job gets a fresh Linux container (an *ephemeral* runner):
it registers, takes one job, deregisters and is deleted, so one run can't leak into the
next. uv's download cache and Python builds live in Docker volumes and survive, so a
job after the first starts quickly.

`scripts/container_checks.sh` is the other tool: it runs the same checks by hand, when
no runner is up.

## One-time setup

1. **Docker.** Install Docker Desktop. In Settings > Resources give it at least 6 CPUs
   (if the Mac has them) and 12 GB of memory; the test suite and Numba need room.
2. **A token that may register runners.** The repository is private, so create a
   fine-grained personal access token at <https://github.com/settings/personal-access-tokens/new>:
   - Repository access: only `asiripanich/choicegraph`.
   - Repository permissions: **Administration: Read and write** (the only one needed).
   - Expiration: as short as you like; the runner stops when it expires.

   The token never goes in the repository. Keep it in your shell:

   ```bash
   export ACCESS_TOKEN=github_pat_...    # or read it from your password manager
   ```

   Every container uses it to ask GitHub for a one-hour registration token, then
   forgets it before the job starts, so the job can't read it.

## Start and stop

```bash
cd ~/GitHub/asiripanich/choicegraph
git checkout main && git pull            # the workflow with the new `runs-on` labels
caffeinate -i scripts/ci_runner/start.sh # keeps the Mac awake while it runs
```

`start.sh` builds the image, then runs one container at a time, starting a new one after
each job. Stop it with Ctrl-C. Settings, all optional:

| Variable | Default | Meaning |
| --- | --- | --- |
| `RUNNERS` | `1` | How many containers at once. Keep it at 1 on a 4-core machine: with two jobs at once, quick tests can pass the 2 s limit. |
| `RUNNER_CPUS`, `RUNNER_MEMORY` | none | Limit per container, such as `3` and `8g`. |
| `REPO` | `asiripanich/choicegraph` | Which repository to serve. |
| `RUNNER_LABELS` | `choicegraph` | Extra labels; the workflow asks for `self-hosted`, `linux`, `choicegraph`. |

A runner shows up in the repository's Settings > Actions > Runners while it waits or
works, and disappears when its job ends.

## What to know

- **Jobs wait while the runner is off.** When the Mac sleeps, Docker is stopped or
  `start.sh` isn't running, pull requests show their checks as "queued". Nothing fails;
  start the runner and they run. `caffeinate -i` stops idle sleep, but not a closed lid
  on battery.
- **Architecture.** On an Apple Silicon Mac the containers are `arm64`, like the
  machine; GitHub's own runners are `x86_64`. Emulating x86_64
  (`DOCKER_DEFAULT_PLATFORM=linux/amd64`) works but is several times slower.
- **Security.** The repository is private, so only people who can push to it start jobs.
  The containers don't mount the Docker socket or any folder of your Mac. Don't point
  this runner at a public repository: a stranger's pull request would run code on your
  machine.
- **Going back.** When Actions minutes return (the quota resets on 1 January), put
  `runs-on: ubuntu-latest` and `enable-cache: true` back in `tests.yml` and stop the
  runner. Nothing else needs undoing; `docker volume rm choicegraph-ci-uv
  choicegraph-ci-uv-python` frees the caches.
- **Runner updates.** The runner version is pinned in the `Dockerfile` (`RUNNER_VERSION`);
  GitHub refuses runners that are too old, so bump it from
  <https://github.com/actions/runner/releases> when a job says so.

## Trying it before the first PR

1. Start the runner as above and wait for "Listening for Jobs" in its output.
2. In the repository, open Actions > tests > Run workflow (the workflow has
   `workflow_dispatch`), and pick the branch with this change.
3. If a job never starts, check that the runner is listed under Settings > Actions >
   Runners with the labels `self-hosted`, `Linux` and `choicegraph`.
