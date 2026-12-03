#!/usr/bin/env bash
# Run the rehearsal on a developer Mac/Linux box with Docker Desktop. The script itself needs GNU userland and
# `flock`, so it runs inside a small Debian container that drives the host Docker daemon through its socket.
# Only rh-* / rh_* objects (and landars-*-blue|green created by the rehearsal) are created and removed;
# your own containers and the landars_* dev volumes are never referenced.
#
#   RH_ONLY=bootstrap,steady deploy/tests/run-local.sh        # subset
#   RH_KEEP=1 deploy/tests/run-local.sh                       # keep the scratch stack for inspection
set -Eeuo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WORK="${RH_WORKDIR:-${TMPDIR:-/tmp}/landars-rehearsal}"
mkdir -p "$WORK"; WORK="$(cd "$WORK" && pwd -P)"

docker image inspect rh-scratch/tools >/dev/null 2>&1 || docker build -q -t rh-scratch/tools - <<'DOCKERFILE' >/dev/null
FROM docker:cli AS cli
FROM debian:bookworm-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends bash curl util-linux coreutils procps python3 python3-yaml openssl ca-certificates >/dev/null && rm -rf /var/lib/apt/lists/*
COPY --from=cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=cli /usr/local/libexec/docker/cli-plugins /usr/local/libexec/docker/cli-plugins
DOCKERFILE

exec docker run --rm -t \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v "$REPO:$REPO:ro" -v "$WORK:$WORK" -w "$REPO" \
  --add-host host.docker.internal:host-gateway \
  -e RH_CONFIRM_SCRATCH_DOCKER=yes -e RH_WIPE_LEFTOVERS=1 -e RH_WORKDIR="$WORK" \
  -e RH_BACKEND_BASE="${RH_BACKEND_BASE:-dedukr/landar-backend:latest}" \
  -e RH_FRONTEND_BASE="${RH_FRONTEND_BASE:-dedukr/landar-frontend-marketplace:latest}" \
  -e RH_NGINX_CONTEXT="$REPO/nginx" -e RH_VERIFY_ADDR=host.docker.internal \
  -e RH_EXPLICIT_PATHS=1 -e RH_ONLY="${RH_ONLY:-all}" -e RH_KEEP="${RH_KEEP:-}" \
  rh-scratch/tools bash "$REPO/deploy/tests/rehearsal.sh"
