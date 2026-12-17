# Image for one ephemeral GitHub Actions runner: it takes one job, then the container
# exits. Linux, so CI's Ubuntu jobs run unchanged. See README.md in this folder.
FROM ubuntu:24.04

# Keep in step with https://github.com/actions/runner/releases, and copy the two
# SHA-256 values from the same release page. The runner updates itself when it is too
# old, but a current pin saves the update at the start of every job.
ARG RUNNER_VERSION=2.339.0
ARG RUNNER_SHA256_AMD64=f0838d46be1acab720e7d01fdb60ff7b3b5b6c763c3de9d045aadfcbbb4a1599
ARG RUNNER_SHA256_ARM64=e129f0ffb318df105d5bfe077981e1e064fda500be5e9f115574f490d0e21429
ARG TARGETARCH

ENV DEBIAN_FRONTEND=noninteractive

# git and curl for checkout and downloads, build-essential for a package that has no
# wheel. libicu74 is the runner's .NET dependency on Ubuntu 24.04. No sudo: jobs run as
# an unprivileged user and stay that way. uv fetches Python itself (astral-sh/setup-uv).
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential ca-certificates curl git libicu74 tzdata unzip \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --shell /bin/bash runner

USER runner
WORKDIR /home/runner/actions-runner

# The cache folders exist in the image and belong to `runner`, so the volumes that
# start.sh mounts on them are writable by the job (a fresh volume copies the owner and
# the mode). choicegraph refuses a kernel cache that is not private to its user, so that
# one is made 0700 here.
RUN mkdir -p /home/runner/.cache/uv /home/runner/.cache/uv-python /home/runner/.cache/choicegraph-testmon \
 && mkdir -m 0700 /home/runner/.cache/choicegraph

RUN case "${TARGETARCH}" in \
      amd64) arch=x64; sha="${RUNNER_SHA256_AMD64}" ;; \
      arm64) arch=arm64; sha="${RUNNER_SHA256_ARM64}" ;; \
      *) echo "unsupported architecture: ${TARGETARCH}" >&2; exit 1 ;; \
    esac \
 && curl -fsSL -o runner.tar.gz \
      "https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/actions-runner-linux-${arch}-${RUNNER_VERSION}.tar.gz" \
 && echo "${sha}  runner.tar.gz" | sha256sum -c - \
 && tar -xzf runner.tar.gz \
 && rm runner.tar.gz

# The runner's other system libraries; needs root.
USER root
RUN ./bin/installdependencies.sh && rm -rf /var/lib/apt/lists/*

COPY --chown=runner:runner entrypoint.sh /home/runner/entrypoint.sh
RUN chmod +x /home/runner/entrypoint.sh

USER runner
# Caches that outlive the container come from volumes that start.sh mounts here. The
# last one holds choicegraph's compiled Numba kernels (choicegraph/_cache.py), shared by
# every job and every runner, so a job loads kernels that an earlier job compiled. The
# testmon one holds main's test record (scripts/ci_tests.py), which pull requests read.
ENV CHOICEGRAPH_TESTMON=/home/runner/.cache/choicegraph-testmon \
    UV_CACHE_DIR=/home/runner/.cache/uv \
    UV_PYTHON_INSTALL_DIR=/home/runner/.cache/uv-python \
    UV_LINK_MODE=copy \
    CHOICEGRAPH_CACHE=/home/runner/.cache/choicegraph
ENTRYPOINT ["/home/runner/entrypoint.sh"]
