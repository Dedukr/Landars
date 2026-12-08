#!/usr/bin/env bash
# Backend quality gate. Runs INSIDE the production image against throwaway Postgres + Redis containers, so the
# code that is tested is exactly the code that will be deployed.
#
#   .github/ci/run-backend-tests.sh <backend-image>
#
# Steps: manage.py check, "no model change without a migration", then the whole test suite.
# The suite has known, pre-existing failures listed in .github/ci/known-backend-failures.txt. The gate fails on
#   * any failure that is NOT in that list (a regression),
#   * a suspiciously small number of tests (discovery silently broken),
# and tells you when a listed failure now passes (so the list can shrink).
set -Eeuo pipefail

IMAGE="${1:?usage: run-backend-tests.sh <backend-image>}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
BASELINE="$HERE/known-backend-failures.txt"
MIN_TESTS="${MIN_TESTS:-1000}"

ID="$$"
NET="ci-tests-$ID"; PG="ci-pg-$ID"; RD="ci-redis-$ID"
LOG="$(mktemp)"
cleanup() { docker rm -f "$PG" "$RD" >/dev/null 2>&1 || true; docker network rm "$NET" >/dev/null 2>&1 || true; }
trap cleanup EXIT

docker network create "$NET" >/dev/null
docker run -d --name "$PG" --network "$NET" --network-alias postgres \
  -e POSTGRES_USER=ci -e POSTGRES_PASSWORD=ci -e POSTGRES_DB=landarsfooddb \
  postgres:15 -c fsync=off -c synchronous_commit=off -c full_page_writes=off >/dev/null
docker run -d --name "$RD" --network "$NET" --network-alias redis redis:7-alpine redis-server --requirepass ci >/dev/null
for _ in $(seq 1 60); do docker exec "$PG" pg_isready -U ci -d landarsfooddb -h localhost >/dev/null 2>&1 && break; sleep 1; done
docker exec "$PG" pg_isready -U ci -d landarsfooddb -h localhost >/dev/null || { echo "postgres did not start"; exit 1; }

# Environment: .github/ci/ci-environment.conf (fake placeholder values) + the throwaway services.
ENVF="$(mktemp)"
grep -E '^[A-Z0-9_]+=' "$HERE/ci-environment.conf" > "$ENVF"
manage() { # manage <manage.py args...>
  docker run --rm --network "$NET" --env-file "$ENVF" \
    -e POSTGRES_HOST=postgres -e POSTGRES_PORT=5432 -e POSTGRES_DB=landarsfooddb -e POSTGRES_USER=ci -e POSTGRES_PASSWORD=ci \
    -e CELERY_BROKER_URL=redis://:ci@redis:6379/0 -e CELERY_RESULT_BACKEND=redis://:ci@redis:6379/0 \
    -e DJANGO_CACHE_REDIS_URL=redis://:ci@redis:6379/1 -e REDIS_PASSWORD=ci \
    -e DEBUG=True -e PYTHONUNBUFFERED=1 \
    "$IMAGE" python manage.py "$@"
}

echo "::group::manage.py check"
manage check
echo "::endgroup::"

echo "::group::makemigrations --check (a model change without a migration would break the deploy)"
manage makemigrations --check --dry-run
echo "::endgroup::"

echo "::group::new migrations are safe while the previous version still serves traffic"
# Migrations the base of this change already has (PR: the target branch; push: the previous commit). Tables created
# by migrations that are NOT there are new in this change: the serving version never writes to them. Without a base
# the check stays strict (only tables created in the same migration are exempt).
SHIPPED="$(mktemp)"; chmod 644 "$SHIPPED"   # read inside the image by its non-root user
base=""
if [[ -n "${GITHUB_BASE_REF:-}" ]]; then
  base="origin/$GITHUB_BASE_REF"
  git -C "$REPO" fetch -q --depth=1 origin "+refs/heads/$GITHUB_BASE_REF:refs/remotes/$base" 2>/dev/null || base=""
elif [[ -n "${GITHUB_EVENT_PATH:-}" && -f "$GITHUB_EVENT_PATH" ]]; then
  base="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("before") or "")' "$GITHUB_EVENT_PATH")"
  [[ "$base" =~ ^[0-9a-f]{40}$ && ! "$base" =~ ^0+$ ]] || base=""
  [[ -z "$base" ]] || git -C "$REPO" fetch -q --depth=1 origin "$base" 2>/dev/null || base=""
fi
if [[ -n "$base" ]] && git -C "$REPO" ls-tree -r --name-only "$base" -- backend >/dev/null 2>&1; then
  git -C "$REPO" ls-tree -r --name-only "$base" -- backend \
    | sed -nE 's#^backend/([^/]+)/migrations/([0-9][^/]*)\.py$#\1.\2#p' >"$SHIPPED"
  echo "base for 'new tables': $base ($(wc -l <"$SHIPPED") migrations)"
else
  echo "no base commit available: only tables created in the same migration count as new"
fi
docker run --rm --env-file "$ENVF" -e DEBUG=True \
  -v "$REPO/deploy/guard_migrations.py:/guard/guard_migrations.py:ro" \
  -v "$HERE/check_new_migrations.py:/ci/check_new_migrations.py:ro" \
  -v "$HERE/migration-baseline.txt:/ci/migration-baseline.txt:ro" \
  -v "$SHIPPED:/ci/shipped-migrations.txt:ro" \
  "$IMAGE" python /ci/check_new_migrations.py
echo "::endgroup::"

# Same coverage as the developer runs by hand: default discovery (".") + the apps default discovery skips
# (api has no __init__.py, reconciliation) addressed explicitly.
API_MODULES=()
while IFS= read -r m; do API_MODULES+=("$m"); done < <(cd "$REPO/backend/api" && ls test*.py 2>/dev/null | sed 's#\.py$##; s#^#api.#')
echo "test labels: . reconciliation ${API_MODULES[*]}"

set +e
manage test . reconciliation "${API_MODULES[@]}" --noinput 2>&1 | tee "$LOG"
set -e

ran="$(sed -n 's/^Ran \([0-9][0-9]*\) tests\{0,1\} in.*/\1/p' "$LOG" | tail -1)"
ran="${ran:-0}"
sed -n -E 's/^((FAIL|ERROR): .*)$/\1/p' "$LOG" | sort -u > "$LOG.failures"
touch "$BASELINE"
sort -u "$BASELINE" | grep -v '^#' | grep -v '^$' > "$LOG.baseline" || true

new="$(comm -13 "$LOG.baseline" "$LOG.failures")"
fixed="$(comm -23 "$LOG.baseline" "$LOG.failures")"

echo
echo "tests run: $ran   failures: $(wc -l < "$LOG.failures" | tr -d ' ')   known/baseline: $(wc -l < "$LOG.baseline" | tr -d ' ')"
if [[ -n "$fixed" ]]; then
  echo "::notice title=Known failures now pass::remove these lines from .github/ci/known-backend-failures.txt:"
  echo "$fixed" | sed 's/^/    /'
fi
if (( ran < MIN_TESTS )); then
  echo "::error title=Too few tests ran::only $ran tests ran (expected at least $MIN_TESTS). Test discovery is broken."
  exit 1
fi
if [[ -n "$new" ]]; then
  echo "::error title=New test failures::these tests fail and are not in the known-failures list:"
  echo "$new" | sed 's/^/    /'
  exit 1
fi
echo "::group::backup/WAL script tests (the repository's shell scripts + bash, which the image does not ship)"
# backend.test_file_storage.BackupGuardTests skips itself inside the plain image. Here it gets what it needs: the
# scripts mounted where BASE_DIR/.. points (/) and bash, installed into this throwaway container only.
SCRIPT_LOG="$(mktemp)"
set +e
docker run --rm -u root --env-file "$ENVF" -e DEBUG=True -e PYTHONUNBUFFERED=1 \
  -v "$REPO/management:/management:ro" -v "$REPO/postgresql:/postgresql:ro" \
  "$IMAGE" sh -c 'apk add --no-cache bash >/dev/null && python manage.py test backend.test_file_storage.BackupGuardTests --noinput' \
  2>&1 | tee "$SCRIPT_LOG"
set -e
echo "::endgroup::"
if ! grep -qE '^OK$' "$SCRIPT_LOG" || grep -qE '^OK \(skipped=' "$SCRIPT_LOG"; then
  echo "::error title=Backup script tests failed::backend.test_file_storage.BackupGuardTests did not pass (or was skipped) with the scripts mounted."
  exit 1
fi

echo "backend gate passed (no new failures)"
