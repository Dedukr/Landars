#!/usr/bin/env bash
# push-tested-image.sh <repo:tag>
# Pushes the image that is already in the local Docker engine (the one the tests ran against) and writes its
# registry digest to $GITHUB_OUTPUT as `digest=sha256:...`. Never rebuilds anything.
set -Eeuo pipefail
ref="${1:?usage: push-tested-image.sh <repo:tag>}"
repo="${ref%:*}"

docker image inspect "$ref" >/dev/null 2>&1 || { echo "::error::$ref is not in the local engine (the tested image must be pushed, not a rebuild)"; exit 1; }
out="$(docker push "$ref")"
printf '%s\n' "$out" | tail -3

# `docker push` ends with "<tag>: digest: sha256:<64 hex> size: N"
digest="$(printf '%s\n' "$out" | sed -n 's/.*digest: \(sha256:[0-9a-f]\{64\}\).*/\1/p' | tail -1)"
[[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "::error::could not read the pushed digest of $ref"; exit 1; }

# The digest must now be what the registry serves for this repository.
docker buildx imagetools inspect "$repo@$digest" >/dev/null || { echo "::error::$repo@$digest is not in the registry after the push"; exit 1; }
echo "pushed $repo@$digest"
echo "digest=$digest" >>"${GITHUB_OUTPUT:-/dev/null}"
