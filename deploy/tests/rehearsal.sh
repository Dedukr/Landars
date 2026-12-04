#!/usr/bin/env bash
# Full rehearsal of the production release procedure on a scratch copy of the stack. NEVER run on a real server.
#
# It builds the "old" single-compose production layout (from the real docker-compose.yml, with every volume,
# network, container and port renamed to rh_*/rh-*), puts data in the database, keeps a constant stream of
# HTTPS requests flowing, and then:
#   1. bootstrap   old layout -> blue/green          (the only release with a few seconds of nginx blip)
#   2. release     blue -> green with a NEW migration  (must show ZERO failed requests, data intact)
#   3. release     green -> blue
#   4. failures    broken frontend / breaking migration / NOT NULL column / fault after the switch / concurrent
#                  release -> each must leave the previous version serving, again with ZERO failed requests
#      along the way: an nginx CONFIG change goes live by reload (no restart, zero failures) and is rolled back
#      with a failed release; old browser tabs still get their JS chunks; the old version's static manifest
#      entries survive; the Celery beat schedule survives the worker swap
#   5. edge        a change that needs nginx recreated is refused unless explicitly allowed
#   5. data        postgres+redis never restarted, volumes untouched, sentinel rows intact
#
# Inputs (environment):
#   RH_CONFIRM_SCRATCH_DOCKER=yes   required: you are on a throwaway Docker daemon (CI runner / dev laptop)
#   RH_WORKDIR                      scratch directory visible to the Docker daemon (bind mounts use it)
#   RH_BACKEND_BASE / RH_FRONTEND_BASE   images the "versions" are derived from
#   RH_NGINX_CONTEXT                path of the nginx build context (repo ./nginx)
#   RH_VERIFY_ADDR                  where published ports are reachable (127.0.0.1; host.docker.internal when this
#                                   script itself runs inside a container)
#   RH_ONLY                         comma list of scenarios to run (default: all)

set -Eeuo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
[[ "${RH_CONFIRM_SCRATCH_DOCKER:-}" == yes ]] || { echo "refusing: set RH_CONFIRM_SCRATCH_DOCKER=yes (this creates and deletes rh-* docker objects)"; exit 2; }
RH="${RH_WORKDIR:?set RH_WORKDIR}"
BACKEND_BASE="${RH_BACKEND_BASE:?}"; FRONTEND_BASE="${RH_FRONTEND_BASE:?}"
NGINX_CTX="${RH_NGINX_CONTEXT:-$REPO/nginx}"
VERIFY_ADDR="${RH_VERIFY_ADDR:-127.0.0.1}"
ONLY="${RH_ONLY:-all}"

PROJECT="$RH/project"          # plays the role of /opt/landars on the server
HP=18080; SP=18443             # rehearsal nginx ports
V1=1111111111111111111111111111111111111111   # the "currently running" old version
V2=2222222222222222222222222222222222222222   # new migration
V3=3333333333333333333333333333333333333333   # new migration
VBADFE=4444444444444444444444444444444444444444
VBREAK=5555555555555555555555555555555555555555
V6=6666666666666666666666666666666666666666      # also carries an nginx CONFIG change (extra server on :8099)
VNOTNULL=7777777777777777777777777777777777777777 # adds a NOT NULL column without db_default
LOADLOG="$RH/load.log"
PASS=0; FAIL=0

c_ok=$'\033[32m'; c_bad=$'\033[31m'; c_dim=$'\033[2m'; c_off=$'\033[0m'
say()    { printf '\n%s### %s%s\n' "$c_dim" "$*" "$c_off"; }
pass()   { PASS=$((PASS + 1)); printf '%s  PASS%s %s\n' "$c_ok" "$c_off" "$*"; }
failed() { FAIL=$((FAIL + 1)); printf '%s  FAIL%s %s\n' "$c_bad" "$c_off" "$*"; }
check()  { local msg=$1; shift; if "$@"; then pass "$msg"; else failed "$msg"; fi; }

want() { [[ "$ONLY" == all || ",$ONLY," == *",$1,"* ]]; }

# ---------------------------------------------------------------------------------- safety net
guard_scratch() {
  local n
  n="$(docker ps -a --format '{{.Names}}' | grep -E '^(landars-|rh-|rh_)' | grep -c . || true)"
  [[ "$n" == 0 ]] || { echo "refusing: containers named landars-*/rh-* already exist. This must be a scratch Docker daemon."; docker ps -a --format '  {{.Names}}' | grep -E '^(landars-|rh-|rh_)'; exit 2; }
}

wipe_rh() { # removes ONLY rehearsal objects (rh-*, rh_*, landars-*-blue|green, the rehearsal compose projects)
  local ids="" f
  for f in 'label=com.docker.compose.project=rh' 'label=com.docker.compose.project=landars-edge' \
           'label=com.docker.compose.project=landars-blue' 'label=com.docker.compose.project=landars-green' \
           'name=^rh-' 'name=^landars-'; do
    ids="$ids $(docker ps -aq --filter "$f" 2>/dev/null | tr '\n' ' ')"
  done
  # shellcheck disable=SC2086
  [[ -z "${ids// /}" ]] || docker rm -f $ids >/dev/null 2>&1 || true
  docker volume ls -q --filter 'name=^rh_' | xargs -r docker volume rm >/dev/null 2>&1 || true
  docker network rm rh_default >/dev/null 2>&1 || true
}

stop_load() { [[ -z "${LOAD_PID:-}" ]] || { kill "$LOAD_PID" 2>/dev/null || true; wait "$LOAD_PID" 2>/dev/null || true; LOAD_PID=""; }; }

# ---------------------------------------------------------------------------------- build the world
setup_project() {
  mkdir -p "$PROJECT/nginx/certs" "$PROJECT/backend/db"
  # certificates the way the server has them
  openssl req -x509 -newkey rsa:2048 -nodes -days 3 -subj "/CN=landarsfood.com" \
    -keyout "$PROJECT/nginx/certs/landarsfood.com.key.pem" -out "$PROJECT/nginx/certs/landarsfood.com.pem" 2>/dev/null
  cp "$PROJECT/nginx/certs/landarsfood.com.pem" "$PROJECT/nginx/certs/cloudflare.crt"

  # .env from the CI placeholder file, with throwaway secrets
  cp "$REPO/.github/ci/ci-environment.conf" "$PROJECT/.env"
  setenv() { if grep -q "^$1=" "$PROJECT/.env"; then sed -i.bak "s#^$1=.*#$1=$2#" "$PROJECT/.env"; else echo "$1=$2" >>"$PROJECT/.env"; fi; }
  setenv SECRET_KEY "$(openssl rand -hex 24)"
  setenv POSTGRES_PASSWORD "$(openssl rand -hex 12)"
  setenv REDIS_PASSWORD "$(openssl rand -hex 12)"
  setenv NEXT_SERVER_ACTIONS_ENCRYPTION_KEY "$(openssl rand -base64 32)"
  setenv POSTGRES_PORT 5432
  setenv DEBUG True
  rm -f "$PROJECT/.env.bak"

  # the OLD layout: the real docker-compose.yml, renamed and prebuilt
  python3 - "$REPO/docker-compose.yml" "$PROJECT/docker-compose.yml" "$V1" "$SP" "$HP" "${RH_POSTGRES_IMAGE:-foodplatform-postgres:latest}" <<'PY'
import sys, yaml
src, dst, v1, sp, hp, pg = sys.argv[1:7]
d = yaml.safe_load(open(src))
for name, svc in d["services"].items():
    svc.pop("build", None)
    svc.pop("ports", None)
    if name in ("backend", "celery", "celery-email", "celery-beat", "static-init"):
        svc["image"] = "rh-scratch/backend:" + v1
    elif name == "frontend-marketplace":
        svc["image"] = "rh-scratch/frontend:" + v1
    elif name == "nginx":
        svc["image"] = "rh-scratch/nginx:" + v1
        svc["ports"] = [f"{hp}:80", f"{sp}:443"]
    elif name == "postgres":
        svc["image"] = pg
for v in d["volumes"].values():
    if v and "name" in v:
        v["name"] = v["name"].replace("landars_", "rh_")
yaml.safe_dump(d, open(dst, "w"), sort_keys=False)
PY
}

cfg_hash() { printf '%s' "$(grep -E "^$1=" "$PROJECT/.env" | head -1 | cut -d= -f2-)" | { sha256sum 2>/dev/null || shasum -a 256; } | cut -d' ' -f1; }

# build_backend <sha> <migration-file-name|-> <migration-body|->  (cumulative: derived from the previous tag)
build_backend() {
  local sha=$1 base=$2 mig_name=${3:--} mig_body=${4:--} extra=${5:-} df
  df="FROM $base
LABEL org.opencontainers.image.revision=$sha"
  if [[ "$mig_name" != - ]]; then
    local b64; b64="$(printf '%s\n' "$mig_body" | base64 | tr -d '\n')"
    df="$df
RUN echo '$b64' | base64 -d > /backend/notifications/migrations/$mig_name.py"
  fi
  [[ -z "$extra" ]] || df="$df
$extra"
  printf '%s\n' "$df" | docker build -q -t "rh-scratch/backend:$sha" - >/dev/null
}

build_frontend() { # build_frontend <sha> [broken]
  local sha=$1 broken=${2:-} df
  df="FROM $FRONTEND_BASE
LABEL org.opencontainers.image.revision=$sha \\
      landars.cfg.api_base_url=$(cfg_hash NEXT_PUBLIC_API_BASE_URL) \\
      landars.cfg.url_base=$(cfg_hash URL_BASE) \\
      landars.cfg.stripe_publishable_key=$(cfg_hash STRIPE_PUBLISHABLE_KEY) \\
      landars.cfg.support_phone=$(cfg_hash NEXT_PUBLIC_SUPPORT_PHONE) \\
      landars.cfg.support_email=$(cfg_hash NEXT_PUBLIC_SUPPORT_EMAIL)"
  df="$df
RUN mkdir -p /app/.next/static/rh && echo '/* chunk of $sha */' > /app/.next/static/rh/$sha.js"
  [[ -z "$broken" ]] || df="$df
CMD [\"sh\",\"-c\",\"echo frontend crashed on purpose; exit 1\"]"
  printf '%s\n' "$df" | docker build -q -t "rh-scratch/frontend:$sha" - >/dev/null
}

build_nginx() { docker build -q --label "org.opencontainers.image.revision=$1" -t "rh-scratch/nginx:$1" "$NGINX_CTX" >/dev/null; }
# same nginx binary, one extra config file: a server on :8099 answering "v2" (checked from inside the container)
build_nginx_conf_change() {
  local b64; b64="$(printf 'server { listen 8099; location / { return 200 "v2"; } }\n' | base64 | tr -d '\n')"
  printf 'FROM rh-scratch/nginx:%s\nRUN echo %s | base64 -d > /etc/nginx/conf.d/rh-version.conf\nLABEL org.opencontainers.image.revision=%s\n' "$1" "$b64" "$1" \
    | docker build -q -t "rh-scratch/nginx:$1" - >/dev/null
}

build_versions() {
  say "building rehearsal images (versions derived from the current backend/frontend/nginx)"
  docker tag "$BACKEND_BASE" rh-scratch/backend:base
  local m2='from django.db import migrations
class Migration(migrations.Migration):
    dependencies = [("notifications", "0001_initial")]
    operations = [migrations.RunSQL("CREATE TABLE IF NOT EXISTS rh_new_table (id serial primary key, note text)", reverse_sql=migrations.RunSQL.noop)]'
  local m3='from django.db import migrations
class Migration(migrations.Migration):
    dependencies = [("notifications", "9001_rh_add_table")]
    operations = [migrations.RunSQL("CREATE TABLE IF NOT EXISTS rh_new_table2 (id serial primary key)", reverse_sql=migrations.RunSQL.noop)]'
  local m5='from django.db import migrations
class Migration(migrations.Migration):
    dependencies = [("notifications", "9002_rh_add_table2")]
    operations = [migrations.RunSQL("DROP TABLE IF EXISTS rh_new_table2", reverse_sql=migrations.RunSQL.noop)]'
  local m7='from django.db import migrations, models
class Migration(migrations.Migration):
    dependencies = [("notifications", "9002_rh_add_table2")]
    operations = [migrations.AddField(model_name="notificationlog", name="rh_flag", field=models.BooleanField(default=False))]'
  build_backend "$V1" rh-scratch/backend:base
  # V2 ships a static file that V3 no longer has: the live V2 must keep resolving it while V3 is rolled out
  build_backend "$V2" "rh-scratch/backend:$V1" 9001_rh_add_table "$m2" \
    "RUN mkdir -p /backend/api/static/rh && echo only-in-v2 > /backend/api/static/rh/only-v2.txt"
  build_backend "$V3" "rh-scratch/backend:$V2" 9002_rh_add_table2 "$m3" "RUN rm -f /backend/api/static/rh/only-v2.txt"
  build_backend "$VBADFE" "rh-scratch/backend:$V3"
  build_backend "$VBREAK" "rh-scratch/backend:$V3" 9003_rh_breaking "$m5"
  build_backend "$V6" "rh-scratch/backend:$V3"
  build_backend "$VNOTNULL" "rh-scratch/backend:$V3" 9004_rh_not_null "$m7"
  local v
  for v in "$V1" "$V2" "$V3" "$V6" "$VBREAK" "$VNOTNULL"; do build_frontend "$v"; done
  build_frontend "$VBADFE" broken
  for v in "$V1" "$V2" "$V3" "$VBADFE" "$VBREAK" "$VNOTNULL"; do build_nginx "$v"; done
  build_nginx "$V6"; build_nginx_conf_change "$V6"
}

# ---------------------------------------------------------------------------------- helpers
LEGACY=(docker compose -p rh -f "$PROJECT/docker-compose.yml")
psql_rh() { docker exec rh-postgres-1 sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -X -qtA -h localhost -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"' _ "$1"; }

legacy_up() {
  say "starting the OLD single-compose production layout (project rh)"
  # Docker Desktop races when several containers copy the image's /backend/media into the SAME fresh volume at
  # once ("mkdir ... file exists"). Populate it once up front, labelled as compose's own volume.
  docker volume create --label com.docker.compose.project=rh --label com.docker.compose.volume=development_files \
    rh_development_files >/dev/null
  docker run --rm -v rh_development_files:/backend/media --entrypoint true "rh-scratch/backend:$V1"
  "${LEGACY[@]}" up -d --wait --wait-timeout 300 2>&1 | tail -3
  "${LEGACY[@]}" exec -T backend python manage.py migrate --noinput >/dev/null
  psql_rh "create table rh_sentinel(id int primary key, note text); insert into rh_sentinel select g, md5(g::text) from generate_series(1,1000) g" >/dev/null
  SENT_BEFORE="$(psql_rh 'select count(*) from rh_sentinel')"
  PG_STARTED="$(docker inspect -f '{{.State.StartedAt}}' rh-postgres-1)"
  REDIS_STARTED="$(docker inspect -f '{{.State.StartedAt}}' rh-redis-1)"
  PG_CID_BEFORE="$(docker inspect -f '{{.Id}}' rh-postgres-1)"
  VOL_CREATED_BEFORE="$(docker volume inspect -f '{{.CreatedAt}}' rh_postgres_data)"
  echo "  sentinel rows: $SENT_BEFORE; legacy site answers: $(curl -sk -o /dev/null -w '%{http_code}' --connect-to "localhost:$SP:$VERIFY_ADDR:$SP" "https://localhost:$SP/health/")"
}

# the server's view: the deploy/ directory copied to <project>/.cd (exactly what the workflow does)
install_scripts() { rm -rf "$PROJECT/.cd"; mkdir -p "$PROJECT/.cd"; cp -R "$REPO/deploy/." "$PROJECT/.cd/"; rm -rf "$PROJECT/.cd/tests"; chmod +x "$PROJECT/.cd/deploy.sh"; }

server_env() { # the environment the real server would have (defaults) + rehearsal knobs
  env PROJECT_PATH="$PROJECT" INFRA_PROJECT=rh PG_VOLUME=rh_postgres_data NGINX_CONTAINER=rh-nginx \
      BACKEND_IMAGE=rh-scratch/backend FRONTEND_IMAGE=rh-scratch/frontend NGINX_IMAGE=rh-scratch/nginx \
      VERIFY_ADDR="$VERIFY_ADDR" SKIP_PULL=1 DRAIN_SECONDS=4 MIN_FREE_GB=1 KEEP_IMAGES=1000 BEAT_VOLUME=rh_celerybeat \
      ${RH_EXPLICIT_PATHS:+CERTS_DIR="$PROJECT/nginx/certs" DB_DIR="$PROJECT/backend/db"} "$@"
}

# release <sha> [flags...] : launch + follow, exactly like the CI workflow. Returns the release exit code.
release() {
  local sha=$1; shift
  server_env "$@" bash "$PROJECT/.cd/deploy.sh" launch --sha "$sha" "${EXTRA_FLAGS[@]}" </dev/null | tee "$RH/launch.out"
  server_env bash "$PROJECT/.cd/deploy.sh" follow
}

start_load() {
  : >"$LOADLOG"
  (
    while :; do
      for p in /health/ / /api/categories/; do
        started="$(date +%s)"
        # HTTP/1.1 on purpose: that is how Cloudflare talks to the origin. (Over Docker Desktop's host.docker.internal
        # proxy, HTTP/2 connections opened exactly during an nginx reload get reset - an artefact of that proxy; measured
        # directly, nginx reload loses nothing for either protocol.)
        res="$(curl -sk --http1.1 -o /dev/null -w '%{http_code} %{time_total}' --max-time 20 --connect-to "localhost:$SP:$VERIFY_ADDR:$SP" "https://localhost:$SP$p" 2>/dev/null)" && rc=0 || rc=$?
        echo "$started $p ${res:-000 20.0} $rc" >>"$LOADLOG"
      done
      # ~4 rounds/s: below nginx's per-IP limit on /api/ (10 r/s). Faster load gets 429 from the rate limiter
      # (on a fast runner it did), which is a measurement artefact, not a dropped request.
      sleep 0.25
    done
  ) &
  LOAD_PID=$!
}
# A window is "requests that STARTED at or after the mark". (A request is logged when it finishes, so counting by
# position would blame a slow request on whichever scenario happens to be running when it ends.)
load_mark() { LOAD_FROM_TS="$(date +%s)"; }
load_report() { # <label> -> sets LOAD_TOTAL LOAD_BAD
  local win; win="$(awk -v t="$LOAD_FROM_TS" '$1 >= t' "$LOADLOG")"
  LOAD_TOTAL="$(grep -c . <<<"$win" || true)"
  LOAD_BAD="$(awk '$3 != 200' <<<"$win" | grep -c . || true)"
  local maxlat; maxlat="$(awk '$4+0 > m {m=$4+0} END{printf "%.2f", m}' <<<"$win")"
  printf '  traffic during %s: %s requests, %s not-200, slowest %ss\n' "$1" "$LOAD_TOTAL" "$LOAD_BAD" "$maxlat"
  if [[ "$LOAD_BAD" != 0 ]]; then
    awk '$3 != 200' <<<"$win" | head -8 | while read -r ts p code t rc; do
      printf '      not-200: %s %s code=%s after %ss (curl exit %s)\n' "$(date -d "@$ts" +%H:%M:%S 2>/dev/null || echo "$ts")" "$p" "$code" "$t" "$rc"
    done
    # what nginx itself logged in that window (upstream refused / timed out / name not resolved ...)
    docker logs --since "$LOAD_FROM_TS" rh-nginx 2>&1 | grep -E '\[(error|crit|alert|emerg)\]' | tail -6 | sed 's/^/      nginx: /' || true
  fi
}
live_release() { curl -sk -o /dev/null -D - --connect-to "localhost:$SP:$VERIFY_ADDR:$SP" "https://localhost:$SP/health/" | tr -d '\r' | awk 'tolower($1)=="x-release:"{print $2}'; }
state_of() { sed -n "s/^$1=//p" "$PROJECT/.cd-state/state.env" 2>/dev/null; }
asset_code() { curl -sk -o /dev/null -w '%{http_code}' --connect-to "localhost:$SP:$VERIFY_ADDR:$SP" "https://localhost:$SP/_next/static/rh/$1.js"; }
conf_v2() { docker exec rh-nginx wget -qO- --tries=1 --timeout=3 http://127.0.0.1:8099/ 2>/dev/null || true; }
nginx_started() { docker inspect -f '{{.State.StartedAt}}' rh-nginx; }
manifest_has() { docker run --rm -v rh_static_volume:/s --entrypoint python "rh-scratch/backend:$V3" -c "import json,sys; sys.exit(0 if '$1' in json.load(open('/s/staticfiles.json'))['paths'] else 1)"; }
beat_schedule_kept() { [[ -n "$(docker run --rm -v rh_celerybeat:/b --entrypoint ls "rh-scratch/backend:$V3" /b 2>/dev/null)" ]]; }
count_containers() { docker ps -a --format '{{.Names}}' | grep -c "$1" || true; }
db_intact() {
  [[ "$(psql_rh 'select count(*) from rh_sentinel')" == "$SENT_BEFORE" ]] \
  && [[ "$(docker inspect -f '{{.State.StartedAt}}' rh-postgres-1)" == "$PG_STARTED" ]] \
  && [[ "$(docker inspect -f '{{.State.StartedAt}}' rh-redis-1)" == "$REDIS_STARTED" ]] \
  && [[ "$(docker inspect -f '{{.Id}}' rh-postgres-1)" == "$PG_CID_BEFORE" ]] \
  && [[ "$(docker volume inspect -f '{{.CreatedAt}}' rh_postgres_data)" == "$VOL_CREATED_BEFORE" ]]
}
EXTRA_FLAGS=()

# ---------------------------------------------------------------------------------- scenarios
sc_refusals() {
  say "SCENARIO refusals: the script must refuse to touch anything it cannot vouch for"
  local out rc
  out="$(server_env PROJECT_PATH=/definitely/not/here STATE_DIR="$PROJECT/.cd-state" bash "$PROJECT/.cd/deploy.sh" run --sha "$V2" --bootstrap 2>&1)" && rc=0 || rc=$?
  check "wrong PROJECT_PATH is refused" test "$rc" != 0 -a -n "$(grep -E 'PROJECT_PATH|not the directory' <<<"$out")"
  out="$(server_env bash "$PROJECT/.cd/deploy.sh" run --sha "$V2" 2>&1)" && rc=0 || rc=$?
  check "old layout without --bootstrap is refused" test "$rc" != 0 -a -n "$(grep -- '--bootstrap' <<<"$out")"
  out="$(server_env PG_VOLUME=rh_wrong_volume bash "$PROJECT/.cd/deploy.sh" run --sha "$V2" --bootstrap 2>&1)" && rc=0 || rc=$?
  check "postgres on an unexpected volume is refused" test "$rc" != 0 -a -n "$(grep -E "not on the named volume" <<<"$out")"
  out="$(server_env bash "$PROJECT/.cd/deploy.sh" run --sha "short" 2>&1)" && rc=0 || rc=$?
  check "malformed sha is refused" test "$rc" != 0
  check "refusals changed nothing (still the old stack, no managed containers)" \
        test "$(count_containers 'landars-')" = 0 -a "$(live_release)" = dev
}

sc_bootstrap_fault() {
  say "SCENARIO bootstrap failure: fault right after nginx was switched -> the OLD nginx and workers are restored"
  load_mark; EXTRA_FLAGS=(--bootstrap); local rc=0
  DEPLOY_TEST_FAULT=after_switch release "$V2" || rc=$?
  EXTRA_FLAGS=()
  load_report "failed bootstrap"
  check "release reported failure" test "$rc" != 0
  check "the OLD nginx is back and serves the old release" test "$(live_release)" = dev
  check "old backend, frontend and workers are running again" \
        test "$(docker inspect -f '{{.State.Running}}' rh-backend-1)" = true -a "$(docker inspect -f '{{.State.Running}}' rh-frontend-marketplace-1)" = true \
             -a "$(docker inspect -f '{{.State.Running}}' rh-celery-1)" = true -a "$(docker inspect -f '{{.State.Running}}' rh-celery-beat-1)" = true
  check "no managed containers left behind" test "$(count_containers 'landars-')" = 0 -a "$(count_containers '^rh-nginx$')" = 0
  check "no state was recorded" test ! -f "$PROJECT/.cd-state/state.env"
  check "traffic recovered (the last 20 requests are all 200)" test "$(tail -20 "$LOADLOG" | awk '$3 != 200' | grep -c . || true)" = 0
  check "data and infrastructure untouched" db_intact
}

sc_bootstrap() {
  say "SCENARIO bootstrap: old single-compose stack -> blue/green (release $V2)"
  load_mark
  EXTRA_FLAGS=(--bootstrap); local rc=0
  release "$V2" || rc=$?
  EXTRA_FLAGS=()
  load_report bootstrap
  check "bootstrap release succeeded" test "$rc" = 0
  check "customers now get release ${V2:0:7}" test "$(live_release)" = "${V2:0:7}"
  check "state: blue is live at $V2" test "$(state_of ACTIVE_SLOT)-$(state_of RELEASE_SHA)" = "blue-$V2"
  check "old app containers and old nginx are gone" test "$(count_containers 'rh-backend-1\|rh-frontend-marketplace-1\|rh-celery\|rh-nginx-1')" = 0
  check "postgres/redis untouched (same container, never restarted, volume intact, 1000 rows)" db_intact
  check "the new migration was applied" test "$(psql_rh "select count(*) from information_schema.tables where table_name='rh_new_table'")" = 1
  check "a verified pre-deploy dump exists" test "$(find "$PROJECT/.cd-state/backups" -name '*.dump' | grep -c .)" -ge 1
  # (suffix match: Docker Desktop reports the host path with its own prefix, e.g. /host_mnt/private/var/...)
  check "nginx reads its config from the host directory (config changes need no restart)" \
        grep -q '/\.cd-state/edge/etc$' <<<"$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/etc/nginx"}}{{.Source}}{{end}}{{end}}' rh-nginx)"
  check "this release's Next.js assets are served by nginx from the shared directory" \
        test "$(asset_code "$V2")" = 200 -a -f "$PROJECT/.cd-state/next-static/rh/$V2.js"
  check "a stray 'docker compose up' in the project dir would only manage postgres+redis" \
        test "$(cd "$PROJECT" && docker compose -p rh config --services | sort | tr '\n' ' ')" = "postgres redis "
  # bootstrap is allowed a short nginx blip; report it
  echo "  bootstrap blip: $(awk -v from="$LOAD_FROM_TS" '$1>=from && $3!=200 {if(!f)f=$1; l=$1; n++} END{if(n) printf "%d failed requests over ~%ds", n, l-f+1; else print "none"}' "$LOADLOG")"
}

sc_steady() {
  say "SCENARIO steady release: blue -> green with a new migration (release $V3)"
  load_mark
  local rc=0; release "$V3" || rc=$?
  load_report "blue->green"
  check "release succeeded" test "$rc" = 0
  check "ZERO failed requests during the release" test "$LOAD_BAD" = 0 -a "$LOAD_TOTAL" -gt 50
  check "customers now get release ${V3:0:7}" test "$(live_release)" = "${V3:0:7}"
  check "state: green is live" test "$(state_of ACTIVE_SLOT)" = green
  check "old slot (blue) fully removed, nothing left over" test "$(count_containers 'landars-.*-blue')" = 0
  check "nginx container was never restarted by a steady release" test "$(docker inspect -f '{{.State.StartedAt}}' rh-nginx)" = "$NGINX_STARTED"
  check "data and infrastructure untouched" db_intact
  check "migration 9002 applied" test "$(psql_rh "select count(*) from information_schema.tables where table_name='rh_new_table2'")" = 1
  check "a browser tab still on ${V2:0:7} gets its lazily-loaded JS chunk (the new frontend does not have it)" \
        test "$(asset_code "$V2")" = 200 -a "$(docker exec landars-frontend-green sh -c "test -e /app/.next/static/rh/$V2.js && echo has || echo lacks")" = lacks
  check "static manifest keeps names only the previous release used (its restarted workers can still render)" manifest_has rh/only-v2.txt
  check "the new release's static names are in the manifest too" manifest_has admin/css/base.css
  check "Celery beat schedule is on the shared volume (a daily job due during the swap is not skipped)" beat_schedule_kept

  say "SCENARIO steady release: green -> blue (release $V6, no migration)"
  load_mark; rc=0; release "$V6" || rc=$?
  load_report "green->blue"
  check "release succeeded" test "$rc" = 0
  check "ZERO failed requests" test "$LOAD_BAD" = 0
  check "customers now get release ${V6:0:7}, slot blue" test "$(live_release)" = "${V6:0:7}" -a "$(state_of ACTIVE_SLOT)" = blue
  check "the new nginx CONFIG is live (extra server answers v2)" test "$(conf_v2)" = v2
  check "...and nginx was reloaded, never restarted" test "$(nginx_started)" = "$NGINX_STARTED"
  check "data and infrastructure untouched" db_intact
}

sc_failures() {
  local rc was_slot was_rel
  was_slot="$(state_of ACTIVE_SLOT)"; was_rel="$(state_of RELEASE_SHA)"

  say "SCENARIO failure: new frontend crashes -> release aborts, old version keeps serving"
  load_mark; rc=0; release "$VBADFE" || rc=$?
  load_report "broken-frontend release"
  check "release reported failure" test "$rc" != 0
  check "ZERO failed requests" test "$LOAD_BAD" = 0
  check "still serving the previous release" test "$(live_release)" = "${was_rel:0:7}" -a "$(state_of ACTIVE_SLOT)" = "$was_slot"
  check "the broken slot was cleaned up" test "$(count_containers "landars-.*-$([[ $was_slot == blue ]] && echo green || echo blue)")" = 0
  check "data and infrastructure untouched" db_intact

  say "SCENARIO failure: breaking migration is blocked before anything is applied"
  load_mark; rc=0; release "$VBREAK" || rc=$?
  load_report "breaking-migration release"
  check "release was refused" test "$rc" != 0
  check "output names the BREAKING migration" grep -q 'BREAKING notifications.9003_rh_breaking' "$PROJECT/.cd-state/runs/$(cat "$PROJECT/.cd-state/runs/LATEST").log"
  check "migration 9003 was NOT applied" test "$(psql_rh "select count(*) from django_migrations where name='9003_rh_breaking'")" = 0
  check "ZERO failed requests, still on the previous release" test "$LOAD_BAD" = 0 -a "$(live_release)" = "${was_rel:0:7}"

  say "SCENARIO failure: a NOT NULL column without db_default is blocked (old version's INSERTs would fail)"
  load_mark; rc=0; release "$VNOTNULL" || rc=$?
  load_report "not-null-column release"
  check "release was refused" test "$rc" != 0
  check "output explains it (AddField ... NOT NULL without db_default)" \
        grep -q 'BREAKING notifications.9004_rh_not_null: AddField' "$PROJECT/.cd-state/runs/$(cat "$PROJECT/.cd-state/runs/LATEST").log"
  check "the column was NOT added" test "$(psql_rh "select count(*) from information_schema.columns where column_name='rh_flag'")" = 0
  check "ZERO failed requests, still on the previous release" test "$LOAD_BAD" = 0 -a "$(live_release)" = "${was_rel:0:7}"

  say "SCENARIO failure: fault injected AFTER the traffic switch -> automatic revert"
  load_mark; EXTRA_FLAGS=(); rc=0
  DEPLOY_TEST_FAULT=after_switch release "$V3" || rc=$?
  load_report "fault-after-switch release"
  check "release reported failure" test "$rc" != 0
  check "traffic is back on the previous release" test "$(live_release)" = "${was_rel:0:7}" -a "$(state_of ACTIVE_SLOT)" = "$was_slot"
  check "ZERO failed requests (switch and switch-back included)" test "$LOAD_BAD" = 0
  check "old workers are running again" test "$(docker inspect -f '{{.State.Running}}' "landars-celery-$was_slot")" = true -a "$(docker inspect -f '{{.State.Running}}' "landars-celery-beat-$was_slot")" = true
  check "the previous nginx config is back too (the release had removed the :8099 server)" test "$(conf_v2)" = v2
  check "no containers of the failed slot remain" test "$(count_containers "landars-.*-$([[ $was_slot == blue ]] && echo green || echo blue)")" = 0
  check "data and infrastructure untouched" db_intact

  say "SCENARIO failure: fault injected after the worker swap (workers verified, before commit)"
  load_mark; rc=0
  DEPLOY_TEST_FAULT=after_workers release "$V3" || rc=$?
  load_report "fault-after-workers release"
  check "release reported failure" test "$rc" != 0
  check "traffic is back on the previous release, old workers + beat running" \
        test "$(live_release)" = "${was_rel:0:7}" -a "$(docker inspect -f '{{.State.Running}}' "landars-celery-$was_slot")" = true
  check "ZERO failed requests" test "$LOAD_BAD" = 0
  check "exactly one celery beat is running" test "$(docker ps --format '{{.Names}}' | grep -c '^landars-celery-beat')" = 1

  say "SCENARIO: a second release while one is running must be refused"
  server_env DEPLOY_TEST_FAULT=hold_10s bash "$PROJECT/.cd/deploy.sh" launch --sha "$V3" </dev/null >/dev/null
  sleep 3
  local out; out="$(server_env bash "$PROJECT/.cd/deploy.sh" run --sha "$V3" 2>&1)" && rc=0 || rc=$?
  check "concurrent release refused" test "$rc" != 0 -a -n "$(grep 'already running' <<<"$out")"
  server_env bash "$PROJECT/.cd/deploy.sh" follow >/dev/null 2>&1 || true
  check "the held release still finished and the site is fine" test "$(live_release)" = "${V3:0:7}"
  check "its nginx config is live: the file it no longer ships was removed (no :8099 server)" test -z "$(conf_v2)"

  say "SCENARIO: breaking migration is applied only when explicitly allowed"
  load_mark; EXTRA_FLAGS=(--allow-breaking-migrations); rc=0
  release "$VBREAK" || rc=$?; EXTRA_FLAGS=()
  load_report "allowed-breaking release"
  check "release succeeded with the override" test "$rc" = 0 -a "$(live_release)" = "${VBREAK:0:7}"
  check "ZERO failed requests" test "$LOAD_BAD" = 0
  check "data and infrastructure untouched" db_intact
}

sc_crash() {
  local rc was_slot
  was_slot="$(state_of ACTIVE_SLOT)"
  say "SCENARIO crash: the release process is SIGKILLed right after the traffic switch (host reboot / OOM killer)"
  load_mark; rc=0; DEPLOY_TEST_FAULT=kill_after_switch release "$V6" || rc=$?
  load_report "killed release"
  check "the killed release reported failure" test "$rc" != 0
  check "customers kept being served (by the new version: nothing could revert it), ZERO failed requests" \
        test "$(live_release)" = "${V6:0:7}" -a "$LOAD_BAD" = 0
  check "state.env still names the old slot (the mismatch the next release must sort out)" test "$(state_of ACTIVE_SLOT)" = "$was_slot"

  load_mark; rc=0; release "$VBREAK" || rc=$?
  load_report "release after the crash"
  check "the next release recognised the interrupted one and succeeded" \
        test "$rc" = 0 -a -n "$(grep -l 'interrupted after its traffic switch' "$PROJECT/.cd-state/runs/$(cat "$PROJECT/.cd-state/runs/LATEST").log")"
  check "live = state, release ${VBREAK:0:7}, ZERO failed requests" \
        test "$(live_release)" = "${VBREAK:0:7}" -a "$(state_of RELEASE_SHA)" = "$VBREAK" -a "$LOAD_BAD" = 0
  check "exactly one Celery beat and both workers running, nothing of the other slot left" \
        test "$(docker ps --format '{{.Names}}' | grep -c '^landars-celery-beat')" = 1 \
             -a "$(docker ps --format '{{.Names}}' | grep -cE "^landars-celery(-email)?-$(state_of ACTIVE_SLOT)$")" = 2 \
             -a "$(count_containers "landars-.*-$([[ $(state_of ACTIVE_SLOT) == blue ]] && echo green || echo blue)")" = 0
  check "data and infrastructure untouched" db_intact
}

sc_edge() {
  local rc out before
  say "SCENARIO edge: a change that needs nginx RECREATED is refused unless explicitly allowed"
  before="$(nginx_started)"
  load_mark; rc=0; EDGE_SPEC=rh-changed-spec release "$V6" || rc=$?
  load_report "refused nginx-recreate release"
  check "release was refused (needs allow_nginx_restart)" \
        test "$rc" != 0 -a -n "$(grep -l 'allow_nginx_restart' "$PROJECT/.cd-state/runs/$(cat "$PROJECT/.cd-state/runs/LATEST").log")"
  check "nginx untouched, still the previous release, ZERO failed requests" \
        test "$(nginx_started)" = "$before" -a "$(live_release)" = "${VBREAK:0:7}" -a "$LOAD_BAD" = 0

  load_mark; rc=0; EXTRA_FLAGS=(--allow-nginx-restart)
  EDGE_SPEC=rh-changed-spec release "$V6" || rc=$?; EXTRA_FLAGS=()
  load_report "allowed nginx-recreate release"
  check "with the flag: release succeeded, nginx was recreated, new config live" \
        test "$rc" = 0 -a "$(nginx_started)" != "$before" -a "$(live_release)" = "${V6:0:7}" -a "$(conf_v2)" = v2
  echo "  nginx recreate blip: $(awk -v from="$LOAD_FROM_TS" '$1>=from && $3!=200 {n++} END{print n+0}' "$LOADLOG") failed requests (expected: a few, only with the flag)"
  check "data and infrastructure untouched" db_intact
}

sc_final() {
  say "FINAL data checks"
  check "sentinel rows still $SENT_BEFORE" test "$(psql_rh 'select count(*) from rh_sentinel')" = "$SENT_BEFORE"
  check "postgres container: same id, same start time (never restarted)" db_intact
  check "exactly one beat, one nginx, no stray one-off containers" \
        test "$(docker ps --format '{{.Names}}' | grep -c '^landars-celery-beat')" = 1 -a "$(docker ps -a --format '{{.Names}}' | grep -c 'run-')" = 0
  check "django_migrations only grew" test "$(psql_rh 'select count(*) from django_migrations')" -ge "$(( $(grep -o 'django_migrations=[0-9]*' "$PROJECT/.cd-state/runs/"*.log | head -1 | cut -d= -f2) ))"
  echo; echo "  state:"; server_env bash "$PROJECT/.cd/deploy.sh" status | sed 's/^/    /'
}


# ---------------------------------------------------------------------------------- Postgres hardening
PGIMG="${RH_POSTGRES_IMAGE:-foodplatform-postgres:latest}"
hba_text() { docker exec rh-postgres-1 sh -c 'cat "$PGDATA/pg_hba.conf"'; }
harden() { server_env DB_HARDEN_PUBLIC_LOG= "$@" bash "$PROJECT/.cd/db-harden.sh" "$ACTION"; }
# what does a client on a NON-private address (203.0.113.0/24, a documentation range) get from Postgres?
public_probe() {
  # the "attacker's guess": a random throwaway value generated at run time (nothing is hard-coded)
  local guess; guess="$(od -An -N12 -tx1 /dev/urandom | tr -d ' \n')"
  docker run --rm --network rh_pubnet -e PGPASSWORD="$guess" --entrypoint psql "$PGIMG" \
    "host=203.0.113.10 user=attacker dbname=landarsfood connect_timeout=6 sslmode=disable" -tAc 'select 1' 2>&1 || true
}

sc_dbharden() {
  say "SCENARIO Postgres hardening: stranger -> password prompt BEFORE, rejected AFTER; app unaffected"
  local orig out rc
  orig="$(hba_text)"
  check "stock pg_hba has the catch-all 'host all all all scram-sha-256'" grep -qE '^host +all +all +all +scram-sha-256' <<<"$orig"

  docker network create --subnet 203.0.113.0/24 rh_pubnet >/dev/null
  docker network connect --ip 203.0.113.10 rh_pubnet rh-postgres-1
  out="$(public_probe)"
  check "BEFORE: a stranger's address gets as far as password checking (guessable!)" grep -q 'password authentication failed' <<<"$out"

  ACTION=apply; rc=0
  out="$(harden HARDEN_ALLOW_RANGES=203.0.113.0/24 2>&1)" || rc=$?
  check "apply that would lock the application out is detected and rolled back" test "$rc" != 0 -a -n "$(grep -i 'rolled back' <<<"$out")"
  check "pg_hba is byte-for-byte the original again" test "$(hba_text)" = "$orig"
  check "the application still works after the rollback (via nginx)" \
        test "$(curl -sk -o /dev/null -w '%{http_code}' --connect-to "localhost:$SP:$VERIFY_ADDR:$SP" "https://localhost:$SP/api/categories/")" = 200

  load_mark; rc=0
  out="$(harden 2>&1)" || rc=$?
  load_report "hardening"
  echo "$out" | sed -n '/Loading it/,$p' | sed 's/^/      /' | head -14
  check "apply succeeded" test "$rc" = 0
  check "ZERO failed requests while the rules were replaced" test "$LOAD_BAD" = 0 -a "$LOAD_TOTAL" -gt 20
  check "the catch-all is gone; internet addresses are rejected" \
        test -z "$(hba_text | grep -E '^host +all +all +all +scram-sha-256')" -a "$(hba_text | grep -cE '^host +all +all +(0\.0\.0\.0/0|::/0) +reject')" = 2
  check "socket / loopback / replication lines untouched (5 trust lines as before)" test "$(hba_text | grep -cE ' trust$')" = "$(grep -cE ' trust$' <<<"$orig")"
  out="$(public_probe)"
  check "AFTER: the same stranger is rejected before any password is asked" grep -q 'pg_hba.conf rejects connection' <<<"$out"

  out="$(harden 2>&1)" || true
  check "apply again is safe: it only reloads and re-verifies" grep -q 'hardened rules are loaded and the application logs in' <<<"$out"
  ACTION=status; rc=0; harden >/dev/null 2>&1 || rc=$?
  check "status reports a safe state" test "$rc" = 0

  ACTION=revert; rc=0; harden >/dev/null 2>&1 || rc=$?
  check "revert restores the original pg_hba exactly" test "$rc" = 0 -a "$(hba_text)" = "$orig"
  out="$(public_probe)"
  check "after revert the stranger can guess passwords again (proves revert really reverts)" grep -q 'password authentication failed' <<<"$out"
  ACTION=apply; harden >/dev/null 2>&1
  out="$(public_probe)"
  check "re-applied: rejected again; this protection stays on for the rest of the rehearsal" grep -q 'pg_hba.conf rejects connection' <<<"$out"
  docker network disconnect rh_pubnet rh-postgres-1 >/dev/null 2>&1 || true
  docker network rm rh_pubnet >/dev/null 2>&1 || true
  check "data and infrastructure untouched" db_intact
}

sc_dbbind() {
  say "SCENARIO Postgres port: recreate with the repo's compose binding -> loopback only, data and hba intact"
  local spec port=15432 hp out
  spec="$(python3 -c "import yaml,sys; print(yaml.safe_load(open('$REPO/docker-compose.yml'))['services']['postgres']['ports'][0])")"
  check "the repo's docker-compose.yml binds Postgres to 127.0.0.1" test "${spec#127.0.0.1:}" != "$spec"
  printf 'services:\n  postgres:\n    ports:\n      - "%s"\n' "${spec//\$\{POSTGRES_PORT\}/$port}" > "$RH/pg-bind.yml"
  load_mark
  "${LEGACY[@]}" -f "$RH/pg-bind.yml" up -d --no-deps --wait --wait-timeout 120 postgres >/dev/null 2>&1
  hp="$(docker port rh-postgres-1 5432/tcp)"
  check "published ONLY on 127.0.0.1 (no 0.0.0.0, no [::])" test "$(grep -c . <<<"$hp")" = 1 -a "${hp#127.0.0.1:"$port"}" != "$hp"
  check "sentinel rows survived the container being recreated" test "$(psql_rh 'select count(*) from rh_sentinel')" = "$SENT_BEFORE"
  check "the data volume is the same one (same creation time)" test "$(docker volume inspect -f '{{.CreatedAt}}' rh_postgres_data)" = "$VOL_CREATED_BEFORE"
  check "the pg_hba hardening lives in the volume and survived the recreate" grep -q 'BEGIN landars-hardening' <<<"$(hba_text)"
  local code=000
  for _ in $(seq 1 30); do
    code="$(curl -sk -o /dev/null -w '%{http_code}' --connect-to "localhost:$SP:$VERIFY_ADDR:$SP" "https://localhost:$SP/api/categories/" || true)"
    [[ "$code" == 200 ]] && break; sleep 2
  done
  check "the application reconnected by itself (via nginx)" test "$code" = 200
  load_report "postgres recreate (a few seconds of DB downtime are inherent here)"
  # the container is new on purpose: start a fresh baseline for the final 'never restarted' checks
  PG_STARTED="$(docker inspect -f '{{.State.StartedAt}}' rh-postgres-1)"; PG_CID_BEFORE="$(docker inspect -f '{{.Id}}' rh-postgres-1)"
}

# ---------------------------------------------------------------------------------- main
main() {
  [[ "${RH_WIPE_LEFTOVERS:-}" != 1 ]] || wipe_rh
  guard_scratch
  wipe_rh
  mkdir -p "$RH"; find "$RH" -mindepth 1 -delete   # RH may itself be a mount point: empty it, do not remove it
  setup_project
  build_versions
  install_scripts
  legacy_up
  start_load
  trap 'stop_load' EXIT
  sleep 3
  if want refusals;  then sc_refusals;  fi
  if want dbharden;  then sc_dbharden;  fi
  if want bootstrapfault; then sc_bootstrap_fault; fi
  if want bootstrap; then sc_bootstrap; fi
  NGINX_STARTED="$(docker inspect -f '{{.State.StartedAt}}' rh-nginx 2>/dev/null || true)"
  if want steady;    then sc_steady;    fi
  if want failures;  then sc_failures;  fi
  if want crash;     then sc_crash;     fi
  if want edge;      then sc_edge;      fi
  if want dbbind;    then sc_dbbind;    fi
  stop_load
  sc_final
  echo; echo "=========================================="
  printf 'REHEARSAL RESULT: %s passed, %s failed\n' "$PASS" "$FAIL"
  echo "=========================================="
  [[ "${RH_KEEP:-}" == 1 ]] || wipe_rh
  [[ "$FAIL" == 0 ]]
}
main "$@"
