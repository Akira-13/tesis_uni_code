# Development image for the PDS thesis project (Phase 1).
# Pinned by digest (resolved via `podman pull debian:trixie-slim` +
# `podman image inspect --format '{{.Digest}}'` on 2026-09-13) so builds are
# reproducible regardless of upstream tag moves.
FROM docker.io/library/debian@sha256:d7e12182ce18b85b93007c1dedf31f2d29e01ccf3182cc4017c709b6259bc132

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc \
        clang \
        cmake \
        ninja-build \
        valgrind \
        python3 \
        python3-venv \
        binutils \
        tshark \
        ca-certificates \
        curl \
    && rm -rf /var/lib/apt/lists/*

# --- Unity test framework (v2.6.1, ThrowTheSwitch) -------------------------
# SHA256 computed locally from the official GitHub release tarball before
# writing this file; verified again here at build time so a tampered or
# corrupted download breaks the build instead of silently proceeding.
ARG UNITY_VERSION=2.6.1
ARG UNITY_SHA256=b41a66d45a6b99758fb3202ace6178177014d52fc524bf1f72687d93e9867292
RUN curl -sL -o /tmp/unity.tar.gz \
        "https://github.com/ThrowTheSwitch/Unity/archive/refs/tags/v${UNITY_VERSION}.tar.gz" \
    && echo "${UNITY_SHA256}  /tmp/unity.tar.gz" | sha256sum -c - \
    && mkdir -p /opt/unity \
    && tar -xzf /tmp/unity.tar.gz -C /opt/unity --strip-components=1 \
    && rm /tmp/unity.tar.gz

# --- Python virtualenv -------------------------------------------------------
# TODO(phase1-followup): pin with `--require-hashes` once the requirements
# file lists hashes for every transitive dependency (out of scope for this
# slice, which only needs pytest for the tools/ smoke test).
RUN python3 -m venv /opt/venv
COPY containers/requirements.txt /tmp/requirements.txt
RUN /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt

ENV PATH="/opt/venv/bin:${PATH}"

WORKDIR /work
