# Image for one ephemeral GitHub Actions runner: it takes one job, then the container
# exits. Linux, so CI's Ubuntu jobs run unchanged. See README.md in this folder.
FROM ubuntu:24.04

# Keep in step with https://github.com/actions/runner/releases. The runner updates
# itself when it is too old, but a current pin saves the update at the start of a job.
ARG RUNNER_VERSION=2.329.0
ARG TARGETARCH

ENV DEBIAN_FRONTEND=noninteractive

# git and curl for checkout and downloads, build-essential for a package that has no
# wheel, jq for the entrypoint. uv fetches Python itself (astral-sh/setup-uv).
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential ca-certificates curl git jq sudo tzdata unzip \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --shell /bin/bash runner

USER runner
WORKDIR /home/runner/actions-runner

RUN case "${TARGETARCH}" in \
      amd64) arch=x64 ;; \
      arm64) arch=arm64 ;; \
      *) echo "unsupported architecture: ${TARGETARCH}" >&2; exit 1 ;; \
    esac \
 && curl -fsSL -o runner.tar.gz \
      "https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/actions-runner-linux-${arch}-${RUNNER_VERSION}.tar.gz" \
 && tar -xzf runner.tar.gz \
 && rm runner.tar.gz

# The runner's own system libraries (libicu and friends); needs root.
USER root
RUN ./bin/installdependencies.sh && rm -rf /var/lib/apt/lists/*

COPY --chown=runner:runner entrypoint.sh /home/runner/entrypoint.sh
RUN chmod +x /home/runner/entrypoint.sh

USER runner
# Caches that outlive the container come from volumes that start.sh mounts here.
ENV UV_CACHE_DIR=/home/runner/.cache/uv \
    UV_PYTHON_INSTALL_DIR=/home/runner/.cache/uv-python \
    UV_LINK_MODE=copy
ENTRYPOINT ["/home/runner/entrypoint.sh"]
