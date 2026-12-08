#!/bin/sh
# Run a command inside the dev container, mounting the repo at /work.
# Usage: containers/run.sh <command> [args...]
# Prefers podman, falls back to docker. POSIX sh only (no bashisms).
set -eu

IMAGE="pds-dev:latest"

if command -v podman >/dev/null 2>&1; then
    ENGINE="podman"
elif command -v docker >/dev/null 2>&1; then
    ENGINE="docker"
else
    echo "error: neither podman nor docker found in PATH" >&2
    exit 1
fi

REPO_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

RUN_ARGS="--rm -v ${REPO_ROOT}:/work:Z -w /work"

if [ "$ENGINE" = "podman" ]; then
    RUN_ARGS="${RUN_ARGS} --userns=keep-id"
fi

# data/ is mounted read-only by default so analysis runs cannot alter inputs.
# Targets that generate data (e.g. `make synth`) set PDS_DATA_MODE=rw.
DATA_MODE="${PDS_DATA_MODE:-ro}"
case "$DATA_MODE" in
    ro|rw) ;;
    *) echo "error: PDS_DATA_MODE must be 'ro' or 'rw'" >&2; exit 1 ;;
esac

if [ -d "${REPO_ROOT}/data" ]; then
    RUN_ARGS="${RUN_ARGS} -v ${REPO_ROOT}/data:/work/data:${DATA_MODE},Z"
fi

# shellcheck disable=SC2086
exec "$ENGINE" run $RUN_ARGS "$IMAGE" "$@"
