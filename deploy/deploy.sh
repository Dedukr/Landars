#!/usr/bin/env bash
# deploy.sh - zero-downtime blue/green release of the application tier. Runs ON THE SERVER.
#
#   deploy.sh preflight                       read-only audit of the server (safe to run any time)
#   deploy.sh status                          what is live right now
#   deploy.sh manage <args>                   python manage.py <args> inside the live backend container
#   deploy.sh logs <service> [-f --tail 100]  logs of a live service (backend|frontend|celery|celery-email|celery-beat|nginx)
#   deploy.sh launch --sha <40-hex> [--bootstrap] [--allow-breaking-migrations] [--allow-nginx-restart]
#                                             start a release in the background (survives SSH loss);
#                                             optional registry token on stdin
#   deploy.sh follow [run-id]                 stream the log of a release, exit with its result
#   deploy.sh run --sha <40-hex> [flags]      the release itself, in the foreground (used by `launch`)
#
# WHAT A RELEASE DOES (steady state, e.g. blue is live and green is idle):
#    1  checks the server: postgres/redis healthy, data volumes present and attached, DB not empty
#    2  pulls the three images by commit SHA and verifies them (revision label, CPU arch, frontend
#       build-time config == server .env)
#    3  dumps the database (pg_dump) and verifies the dump
#    4  refreshes shared static files (additive) and starts the NEW slot (green) NEXT TO the live one
#    5  refuses breaking migrations (unless explicitly allowed), then applies migrations
#    6  smoke-tests the new slot directly (backend, frontend, API, Celery task import)
#    7  flips nginx to the new slot (and, if it changed, to the new nginx config): atomic file writes +
#       `nginx -t` + `nginx -s reload` - no restart, no dropped request
#    8  swaps Celery workers/beat, then drains and removes the old slot
#   Any failure before step 8 leaves (or puts) the OLD version serving; nothing is ever done to the data.
#
# WHAT IT NEVER DOES: `compose down`, volume/network removal or prune, `docker rm -v`, DROP/TRUNCATE,
# touching the postgres or redis containers. (deploy/tests/lint.sh fails CI if this file ever does.)

set -Eeuo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "$SELF_DIR/lib.sh"

DEPLOY_HOME="$SELF_DIR"

# ------------------------------------------------------------------ configuration
# Every value can be overridden from the environment (the rehearsal does); production uses the defaults and
# what bootstrap discovers from the running stack (persisted in $STATE_DIR/config.env).
if [[ -z "${PROJECT_PATH:-}" && "$(basename "$SELF_DIR")" == ".cd" ]]; then PROJECT_PATH="$(dirname "$SELF_DIR")"; fi
PROJECT_PATH="${PROJECT_PATH:-}"
STATE_DIR="${STATE_DIR:-${PROJECT_PATH:+$PROJECT_PATH/.cd-state}}"
REGISTRY_NS="${REGISTRY_NS:-dedukr}"
BACKEND_IMAGE="${BACKEND_IMAGE:-$REGISTRY_NS/landar-backend}"
FRONTEND_IMAGE="${FRONTEND_IMAGE:-$REGISTRY_NS/landar-frontend-marketplace}"
NGINX_IMAGE="${NGINX_IMAGE:-$REGISTRY_NS/landar-nginx}"
INFRA_PROJECT="${INFRA_PROJECT:-landars}"
PG_VOLUME="${PG_VOLUME:-landars_postgres_data}"
DRAIN_SECONDS="${DRAIN_SECONDS:-20}"
SKIP_PULL="${SKIP_PULL:-0}"
# ci     = IMAGE_DIGESTS are what CI just built and pushed: pulled, and recorded for later rollbacks
# record = redeploy/rollback: use the digests recorded when this server ran the commit from a CI build
# empty  = manual run on the server (IMAGE_DIGESTS optional)
DIGEST_SOURCE="${DIGEST_SOURCE:-}"
VERIFY_ADDR="${VERIFY_ADDR:-127.0.0.1}"
KEEP_IMAGES="${KEEP_IMAGES:-4}"
KEEP_BACKUPS="${KEEP_BACKUPS:-7}"
MIN_FREE_GB="${MIN_FREE_GB:-3}"
# Celery beat's schedule (when each periodic task last ran) survives releases on this small volume, so a daily job
# whose time falls inside the worker swap is run late instead of being skipped. Not data: losing it is harmless.
BEAT_VOLUME="${BEAT_VOLUME:-landars_celerybeat}"

# Names that bootstrap discovers (and persists) unless given explicitly.
INFRA_NETWORK="${INFRA_NETWORK:-}"
STATIC_VOLUME="${STATIC_VOLUME:-}"
MEDIA_VOLUME="${MEDIA_VOLUME:-}"
NGINX_CONTAINER="${NGINX_CONTAINER:-}"
CERTS_DIR="${CERTS_DIR:-}"
DB_DIR="${DB_DIR:-}"
ENV_FILE="${ENV_FILE:-}"
HTTP_PORT="${HTTP_PORT:-}"
HTTPS_PORT="${HTTPS_PORT:-}"

RELEASE_SHA=""
BOOTSTRAP=0
ALLOW_BREAKING=0
ALLOW_NGINX_RESTART=0
PHASE="init"          # init -> prepared -> switched -> committed (drives the failure handler)
MODE=""               # steady | bootstrap
OLD_SLOT=""           # blue | green | legacy
NEW_SLOT=""
PREV_NGINX_CID=""
PULL_CFG=""

# ------------------------------------------------------------------ small helpers
# Test-only hook used by deploy/tests/rehearsal.sh to prove the rollback paths. Inert unless the environment
# variable DEPLOY_TEST_FAULT is set, which nothing in production does.
fault_point() {
  case "${DEPLOY_TEST_FAULT:-}" in
    "$1") die "injected fault: $1" ;;
    hold_10s) if [[ "$1" == start ]]; then log "test hold: sleeping 10s"; sleep 10; fi ;;
    kill_after_switch) if [[ "$1" == after_switch ]]; then log "test: SIGKILL right after the switch"; kill -9 $$; fi ;;
  esac
}

slot_other() { [[ "$1" == blue ]] && echo green || echo blue; }
short_sha()  { printf '%s' "${1:0:7}"; }

require_state_dir() {
  [[ -n "$STATE_DIR" ]] || die "STATE_DIR / PROJECT_PATH is not set"
  ACTIVE_DIR="$STATE_DIR/active"; RENDER_DIR="$STATE_DIR/render"
  BACKUP_DIR="$STATE_DIR/backups"; RUNS_DIR="$STATE_DIR/runs"
  EDGE_DIR="$STATE_DIR/edge"; EDGE_CONF="$EDGE_DIR/etc"; EDGE_STAGE="$EDGE_DIR/stage"; EDGE_PREV="$EDGE_DIR/prev"
  NEXT_STATIC_DIR="$STATE_DIR/next-static"
  DIGEST_DIR="$STATE_DIR/digests"
}

load_persisted_config() {
  local cfg="$STATE_DIR/config.env" line k v
  if [[ ! -f "$cfg" ]]; then : "${NGINX_CONTAINER:=landars-nginx}"; return 0; fi
  # Parsed as plain KEY=VALUE (never sourced): the file only ever holds paths/names written by us.
  while IFS= read -r line; do
    [[ "$line" =~ ^([A-Z_]+)=(.*)$ ]] || continue
    k="${BASH_REMATCH[1]}"; v="${BASH_REMATCH[2]}"
    case "$k" in
      INFRA_NETWORK|STATIC_VOLUME|MEDIA_VOLUME|NGINX_CONTAINER|CERTS_DIR|DB_DIR|ENV_FILE|HTTP_PORT|HTTPS_PORT|INFRA_PROJECT|PG_VOLUME)
        [[ -n "${!k:-}" ]] || printf -v "$k" '%s' "$v" ;;   # an explicit environment value wins
    esac
  done <"$cfg"
  : "${NGINX_CONTAINER:=landars-nginx}"
}

persist_config() {
  atomic_write "$STATE_DIR/config.env" <<EOF
INFRA_PROJECT=$INFRA_PROJECT
INFRA_NETWORK=$INFRA_NETWORK
PG_VOLUME=$PG_VOLUME
STATIC_VOLUME=$STATIC_VOLUME
MEDIA_VOLUME=$MEDIA_VOLUME
NGINX_CONTAINER=$NGINX_CONTAINER
CERTS_DIR=$CERTS_DIR
DB_DIR=$DB_DIR
ENV_FILE=$ENV_FILE
HTTP_PORT=$HTTP_PORT
HTTPS_PORT=$HTTPS_PORT
EOF
}

state_get() { # state_get KEY  (from $STATE_DIR/state.env)
  [[ -f "$STATE_DIR/state.env" ]] || return 0
  sed -n "s/^$1=//p" "$STATE_DIR/state.env" | head -1
}

write_state() { # <slot> <sha> <nginx-sha>
  local prev; prev="$(state_get RELEASE_SHA)"
  atomic_write "$STATE_DIR/state.env" <<EOF
ACTIVE_SLOT=$1
RELEASE_SHA=$2
NGINX_RELEASE=$3
PREVIOUS_SHA=$prev
DEPLOYED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
EOF
  printf '%s %s %s ok\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" "$2" >>"$STATE_DIR/history.log"
}

active_slot_from_nginx() { # slot named in the live upstream file, or empty
  [[ -f "$ACTIVE_DIR/upstream.conf" ]] || return 0
  sed -n 's/^set \$backend_host backend-\([a-z]*\):8000;.*/\1/p' "$ACTIVE_DIR/upstream.conf" | head -1
}

# ------------------------------------------------------------------ compose wrappers
export_compose_env() {
  export ENV_FILE DB_DIR STATIC_VOLUME MEDIA_VOLUME INFRA_NETWORK CERTS_DIR ACTIVE_DIR \
         BACKEND_IMAGE FRONTEND_IMAGE NGINX_IMAGE NGINX_CONTAINER HTTP_PORT HTTPS_PORT BEAT_VOLUME NEXT_STATIC_DIR
  export EDGE_CONF_DIR="$EDGE_CONF" EDGE_SPEC="${EDGE_SPEC:-$(edge_spec_hash)}"
  export RELEASE_SHA RELEASE_TAG="$RELEASE_SHA"
  export NGINX_TAG="${NGINX_TAG:-$RELEASE_SHA}"
}

render_templates() {
  local slot
  mkdir -p "$RENDER_DIR"
  for slot in blue green; do
    sed "s/__SLOT__/$slot/g" "$DEPLOY_HOME/compose/slot.yml" | atomic_write "$RENDER_DIR/slot-$slot.yml"
  done
  cp -f "$DEPLOY_HOME/compose/edge.yml" "$RENDER_DIR/edge.yml"
}

dc_slot() { local slot=$1; shift; docker compose -p "landars-$slot" --env-file "$ENV_FILE" -f "$RENDER_DIR/slot-$slot.yml" "$@"; }
dc_edge() { docker compose -p landars-edge --env-file "$ENV_FILE" -f "$RENDER_DIR/edge.yml" "$@"; }

# ------------------------------------------------------------------ discovery + hard invariants
check_tools() {
  local c
  for c in docker curl flock sed grep awk; do need_cmd "$c"; done
  docker info >/dev/null 2>&1 || die "cannot talk to the Docker daemon (is the SSH user in the docker group?)"
  docker compose version >/dev/null 2>&1 || die "docker compose plugin is not available"
}

pg_exec() { # run SQL in the postgres container; password never leaves the container
  docker exec "$PG_CID" sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -X -qtA -h localhost -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -c "$1"' _ "$1"
}

discover_infra() {
  PG_CID="$(infra_cid postgres)"
  REDIS_CID="$(infra_cid redis)"
  local workdir
  workdir="$(cinfo '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$PG_CID")"

  # The compose project directory the stack was started from must be the one we were told about.
  if [[ -n "$PROJECT_PATH" && -n "$workdir" && "$workdir" != "$PROJECT_PATH" ]]; then
    die "PROJECT_PATH ($PROJECT_PATH) is not the directory the running stack was started from ($workdir). Fix the PROJECT_PATH secret - refusing to continue."
  fi
  : "${INFRA_NETWORK:=${INFRA_PROJECT}_default}"
  : "${ENV_FILE:=${workdir:-$PROJECT_PATH}/.env}"

  # --- the data must live exactly where we think it does
  [[ "$(mount_type "$PG_CID" /var/lib/postgresql/data)" == "volume" && "$(mount_source "$PG_CID" /var/lib/postgresql/data)" == "$PG_VOLUME" ]] \
    || die "postgres data directory is not on the named volume '$PG_VOLUME'. Refusing to deploy."
  docker volume inspect "$PG_VOLUME" >/dev/null 2>&1 || die "volume $PG_VOLUME does not exist"
  [[ "$(container_state "$PG_CID")" == healthy ]] || die "postgres container is not healthy"
  [[ "$(container_state "$REDIS_CID")" == healthy ]] || die "redis container is not healthy"

  local c nets
  for c in "$PG_CID:postgres" "$REDIS_CID:redis"; do
    nets="$(cinfo "{{range \$k,\$v := .NetworkSettings.Networks}}{{if eq \$k \"$INFRA_NETWORK\"}}{{range \$v.Aliases}}{{.}} {{end}}{{end}}{{end}}" "${c%%:*}")"
    [[ " $nets " == *" ${c##*:} "* ]] || die "${c##*:} is not reachable as '${c##*:}' on network $INFRA_NETWORK (aliases seen: '${nets}')"
  done
  docker network inspect "$INFRA_NETWORK" >/dev/null 2>&1 || die "network $INFRA_NETWORK does not exist"

  # --- the database must be the real one, not a fresh empty cluster
  local migs tables
  migs="$(pg_exec 'select count(*) from django_migrations' 2>/dev/null || echo err)"
  [[ "$migs" =~ ^[0-9]+$ && "$migs" -gt 0 ]] \
    || die "database has no django_migrations rows (got '$migs'): it looks empty or unreachable. Refusing to touch it."
  tables="$(pg_exec "select count(*) from information_schema.tables where table_schema='public'")"
  DB_MIGRATIONS_BEFORE="$migs"; DB_TABLES_BEFORE="$tables"
  ok "postgres healthy on volume $PG_VOLUME; django_migrations=$migs, public tables=$tables"
}

# Where static/media/certs/db dirs are mounted today: learn it from the running legacy stack (so we reuse the
# exact same host paths) or from persisted config. Called before the first deploy only.
discover_from_legacy() {
  local bk nx workdir
  bk="$(docker ps -q --filter "label=com.docker.compose.project=$INFRA_PROJECT" --filter "label=com.docker.compose.service=backend" | head -1)"
  nx="$(docker ps -q --filter "label=com.docker.compose.project=$INFRA_PROJECT" --filter "label=com.docker.compose.service=nginx" | head -1)"
  [[ -n "$bk" && -n "$nx" ]] || die "no running legacy backend/nginx found in compose project '$INFRA_PROJECT' - cannot bootstrap"
  workdir="$(cinfo '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$bk")"

  [[ -n "$STATIC_VOLUME" ]] || STATIC_VOLUME="$(mount_source "$bk" /backend/static)"
  [[ -n "$MEDIA_VOLUME"  ]] || MEDIA_VOLUME="$(mount_source "$bk" /backend/media)"
  [[ -n "$DB_DIR"        ]] || DB_DIR="$(mount_source "$bk" /backend/db)"
  [[ -n "$CERTS_DIR"     ]] || CERTS_DIR="$(mount_source "$nx" /etc/ssl/landarsfood)"
  [[ -n "$HTTP_PORT"     ]] || HTTP_PORT="$(docker port "$nx" 80/tcp | head -1 | sed 's/.*://')"
  [[ -n "$HTTPS_PORT"    ]] || HTTPS_PORT="$(docker port "$nx" 443/tcp | head -1 | sed 's/.*://')"
  [[ -n "$ENV_FILE"      ]] || ENV_FILE="$workdir/.env"
  [[ -n "$STATIC_VOLUME" && -n "$MEDIA_VOLUME" && -n "$DB_DIR" && -n "$CERTS_DIR" && -n "$HTTP_PORT" && -n "$HTTPS_PORT" ]] \
    || die "could not discover mounts/ports from the running stack (static='$STATIC_VOLUME' media='$MEDIA_VOLUME' db='$DB_DIR' certs='$CERTS_DIR' ports='$HTTP_PORT/$HTTPS_PORT')"
}

validate_config() {
  [[ -f "$ENV_FILE" && -r "$ENV_FILE" ]] || die "env file not found/readable: $ENV_FILE"
  [[ -d "$CERTS_DIR" ]] || die "certificate directory not found: $CERTS_DIR"
  [[ -s "$CERTS_DIR/landarsfood.com.pem" || -s "$CERTS_DIR/localhost.crt" ]] || warn "no certificate files found in $CERTS_DIR"
  docker volume inspect "$STATIC_VOLUME" >/dev/null 2>&1 || die "static volume '$STATIC_VOLUME' does not exist (refusing to create an empty one)"
  docker volume inspect "$MEDIA_VOLUME"  >/dev/null 2>&1 || die "media volume '$MEDIA_VOLUME' does not exist (refusing to create an empty one)"
  local free
  free="$(df -Pk "$(dirname "$STATE_DIR")" | awk 'NR==2{printf "%d", $4/1024/1024}')"
  (( free >= MIN_FREE_GB )) || die "only ${free}GB free on the state disk (need >= ${MIN_FREE_GB}GB)"
  local avail_mb; avail_mb="$(awk '/MemAvailable/{printf "%d",$2/1024}' /proc/meminfo 2>/dev/null || echo 0)"
  [[ "$avail_mb" -eq 0 || "$avail_mb" -ge 1200 ]] || warn "only ${avail_mb}MB RAM available: running two copies of the web tier side by side may be tight"
}

# Things on the server that could destroy data no matter how safe this pipeline is. Warnings only.
# (The patterns are spelled with [] so that this file passes its own safety lint.)
audit_hazards() {
  local v major f txt cron
  v="$(docker version -f '{{.Server.Version}}' 2>/dev/null || echo 0)"; major="${v%%.*}"
  if [[ "$major" =~ ^[0-9]+$ ]] && (( major < 23 )); then
    warn "Docker $v: on Docker < 23 'docker volume pr""une' also deletes NAMED volumes that no running container uses (e.g. the database while postgres is stopped). Never run it here; upgrade Docker."
  fi
  for f in "$PROJECT_PATH/management/rollback.sh" "$PROJECT_PATH/management/deploy.sh"; do
    [[ -f "$f" ]] || continue
    txt="$(cat "$f")"
    if grep -qiE '[d]rop database|compose [d]own|volume [p]rune' <<<"$txt"; then
      warn "$f on this server is the OLD script that stops the whole stack / removes the database. Do not run it; replace it with the repository version (it is a stub now)."
    fi
  done
  cron="$(crontab -l 2>/dev/null || true)"
  if grep -qE 'compose ([d]own|up|pull)|[p]rune|management/(deploy|rollback)\.sh' <<<"$cron"; then
    warn "the crontab of $(id -un) runs docker compose / cleanup commands or the old management scripts - review it (crontab -l)"
  fi
}

detect_mode() {
  local edge legacy
  edge="$(docker ps -aq --filter "label=com.docker.compose.project=landars-edge" --filter "label=com.docker.compose.service=nginx")"
  legacy="$(docker ps -q --filter "label=com.docker.compose.project=$INFRA_PROJECT" --filter "label=com.docker.compose.service=nginx")"

  if [[ -f "$STATE_DIR/state.env" && -n "$edge" ]]; then
    MODE=steady
    OLD_SLOT="$(state_get ACTIVE_SLOT)"
    local live; live="$(active_slot_from_nginx)"
    [[ "$OLD_SLOT" == blue || "$OLD_SLOT" == green ]] || die "state.env has an invalid ACTIVE_SLOT '$OLD_SLOT'"
    [[ "$(container_state "$NGINX_CONTAINER")" == healthy ]] || die "nginx container '$NGINX_CONTAINER' is not healthy"
    if [[ "$live" != "$OLD_SLOT" ]]; then adopt_live_slot "$live"; fi
    [[ "$(container_state "landars-backend-$OLD_SLOT")" == healthy ]] || die "the live slot '$OLD_SLOT' backend is not healthy - refusing to deploy on top of a sick system"
    NEW_SLOT="$(slot_other "$OLD_SLOT")"
  elif [[ ! -f "$STATE_DIR/state.env" && -n "$legacy" ]]; then
    (( BOOTSTRAP )) || die "this server still runs the old all-in-one compose stack. The first release must be started explicitly with --bootstrap (workflow input 'bootstrap')."
    MODE=bootstrap
    OLD_SLOT=legacy
    NEW_SLOT=blue
  else
    die "cannot tell what is running (state.env: $([[ -f $STATE_DIR/state.env ]] && echo present || echo absent), managed nginx: ${edge:-none}, legacy nginx: ${legacy:-none}). Refusing to create a new stack from scratch."
  fi
  log "mode=$MODE  live=$OLD_SLOT  deploying-to=$NEW_SLOT"
}

# A release that was killed (host reboot, OOM killer) between the traffic switch and recording its result leaves
# nginx on the new slot while state.env still names the old one. If the slot nginx points at is healthy and really
# answers through nginx, that is what customers get: record it and carry on. The interrupted release may not have
# reached its worker swap, so the Celery beat/workers can still be those of the other (now idle) slot, or stopped:
# ensure_live_workers (right after the templates are rendered) moves them to the live slot BEFORE the idle slot's
# leftovers are removed. Anything less clear: stop.
ADOPTED_REL=""
adopt_live_slot() { # <slot nginx points at>
  local live=$1 rel
  [[ "$live" == blue || "$live" == green ]] || die "state says '$OLD_SLOT' is live but nginx points at '${live:-nothing}'. Needs a human (docs/CICD_RUNBOOK.md)."
  [[ "$(container_state "landars-backend-$live")" == healthy ]] || die "state says '$OLD_SLOT' is live, nginx points at '$live' whose backend is not healthy. Needs a human (docs/CICD_RUNBOOK.md)."
  rel="$(cinfo '{{index .Config.Labels "landars.release"}}' "landars-backend-$live")"
  [[ "$rel" =~ ^[0-9a-f]{40}$ ]] || die "slot '$live' carries no valid release label. Needs a human."
  VERIFY_HOST=localhost verify_via_nginx "$(short_sha "$rel")" || die "nginx points at '$live' but it does not answer as release $(short_sha "$rel"). Needs a human."
  warn "an earlier release was interrupted after its traffic switch: nginx serves slot '$live' (release $(short_sha "$rel")) while state.env said '$OLD_SLOT'. Adopting what customers actually get."
  OLD_SLOT="$live"
  ADOPTED_REL="$rel"
  # state.env is written by ensure_live_workers, only once Celery runs in this slot: if moving the workers fails,
  # the next release sees the same mismatch and tries again instead of removing the idle slot's (only) workers.
}

# After adopt_live_slot: the live slot must run Celery (beat + both workers) before anything removes the idle slot,
# where the only workers may still be. Never two beats: the idle slot's beat/workers stop first. If the live slot's
# workers cannot start, the idle ones are started again and the release stops (nothing else was changed).
ensure_live_workers() {
  [[ -n "$ADOPTED_REL" ]] || return 0
  local live=$OLD_SLOT idle s missing=0 ids
  idle="$(slot_other "$live")"
  for s in celery-beat celery celery-email; do
    [[ -n "$(docker ps -q --filter "name=^landars-$s-$live\$")" ]] || missing=1
  done
  if (( ! missing )); then
    write_state "$live" "$ADOPTED_REL" "$(running_nginx_tag)"
    ok "Celery beat/workers already run in the live slot $live; recorded it as live"
    return 0
  fi
  warn "the interrupted release did not finish its worker swap: moving Celery beat/workers to the live slot $live"
  ids="$(for s in celery-beat celery celery-email; do docker ps -q --filter "name=^landars-$s-$idle\$"; done | tr '\n' ' ')"
  # shellcheck disable=SC2086
  [[ -z "${ids// /}" ]] || docker stop -t 100 $ids >/dev/null 2>&1 || true
  if ! ( RELEASE_SHA="$ADOPTED_REL"; export_compose_env
         dc_slot "$live" up -d --no-deps "celery-$live" "celery-email-$live" "celery-beat-$live" >/dev/null ); then
    # whatever part of the live slot's Celery did start goes down again first: never two beats or two worker pools
    local partial
    partial="$(for s in celery-beat celery celery-email; do docker ps -q --filter "name=^landars-$s-$live\$"; done | tr '\n' ' ')"
    # shellcheck disable=SC2086
    [[ -z "${partial// /}" ]] || docker stop -t 100 $partial >/dev/null 2>&1 || true
    # shellcheck disable=SC2086
    [[ -z "${ids// /}" ]] || docker start $ids >/dev/null 2>&1 || true
    die "could not start Celery in the live slot $live; the previous workers were started again and state.env was left unchanged. Needs a human (docs/CICD_RUNBOOK.md)."
  fi
  write_state "$live" "$ADOPTED_REL" "$(running_nginx_tag)"
  ok "Celery beat/workers run in the live slot $live (release $(short_sha "$ADOPTED_REL")); recorded it as live"
}

# ------------------------------------------------------------------ images
# IMAGE_DIGESTS="backend=sha256:..,frontend=sha256:..,nginx=sha256:.." (set by the workflow): the exact images CI
# tested. They are pulled BY DIGEST, so a tag re-pushed to the registry in the meantime cannot reach the server.
digest_for() { # <backend|frontend|nginx>
  local kv
  local all="${IMAGE_DIGESTS:-}"
  for kv in ${all//,/ }; do [[ "${kv%%=*}" == "$1" ]] && { printf '%s' "${kv#*=}"; return 0; }; done
  return 0
}

DIGEST_RE='^backend=sha256:[0-9a-f]{64},frontend=sha256:[0-9a-f]{64},nginx=sha256:[0-9a-f]{64}$'
pull_and_verify_images() {
  local img ref rev arch want kind dg rec="$DIGEST_DIR/$RELEASE_SHA"
  want="$(docker version -f '{{.Server.Arch}}')"
  case "$DIGEST_SOURCE" in
    ci)
      [[ "${IMAGE_DIGESTS:-}" =~ $DIGEST_RE ]] || die "DIGEST_SOURCE=ci without valid IMAGE_DIGESTS" ;;
    record)
      # A registry tag can be re-pushed by anyone holding a write token: a rollback trusts only what THIS server
      # recorded when it ran the commit from a fresh CI build.
      [[ -z "${IMAGE_DIGESTS:-}" ]] || die "a redeploy must not bring its own digests"
      [[ -f "$rec" ]] || die "this server has no recorded image digests for $(short_sha "$RELEASE_SHA"): only a commit it already ran from a CI build can be redeployed by SHA. To ship this code, get it onto main and deploy the tip (empty sha). Nothing was changed."
      IMAGE_DIGESTS="$(head -1 "$rec")"
      [[ "$IMAGE_DIGESTS" =~ $DIGEST_RE ]] || die "the recorded digests for $(short_sha "$RELEASE_SHA") ($rec) are malformed"
      log "redeploy: using the digests recorded when this server first ran $(short_sha "$RELEASE_SHA")" ;;
    "") ;;
    *) die "unknown DIGEST_SOURCE '$DIGEST_SOURCE'" ;;
  esac
  if [[ "$SKIP_PULL" != 1 && -z "${IMAGE_DIGESTS:-}" ]]; then
    warn "no IMAGE_DIGESTS given (manual run?): pulling by tag, without digest pinning"
  fi
  for kind in backend frontend nginx; do
    case "$kind" in backend) img="$BACKEND_IMAGE" ;; frontend) img="$FRONTEND_IMAGE" ;; nginx) img="$NGINX_IMAGE" ;; esac
    ref="$img:$RELEASE_SHA"
    if [[ "$SKIP_PULL" != 1 ]]; then
      dg="$(digest_for "$kind")"
      if [[ -n "${IMAGE_DIGESTS:-}" ]]; then
        [[ "$dg" =~ ^sha256:[0-9a-f]{64}$ ]] || die "IMAGE_DIGESTS has no valid digest for $kind"
        log "pull $img@$dg"
        DOCKER_CONFIG="${PULL_CFG:-${DOCKER_CONFIG:-$HOME/.docker}}" tmo 1200 docker pull -q "$img@$dg" >/dev/null \
          || die "could not pull $img@$dg (was it built and pushed for this commit?)"
        docker tag "$img@$dg" "$ref"
      else
        log "pull $ref"
        DOCKER_CONFIG="${PULL_CFG:-${DOCKER_CONFIG:-$HOME/.docker}}" tmo 1200 docker pull -q "$ref" >/dev/null \
          || die "could not pull $ref (was it built and pushed for this commit?)"
      fi
    fi
    docker image inspect "$ref" >/dev/null 2>&1 || die "image $ref is not present"
    rev="$(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$ref")"
    [[ "$rev" == "$RELEASE_SHA" ]] || die "$ref carries revision label '$rev' - not built from commit $RELEASE_SHA"
    arch="$(docker image inspect -f '{{.Architecture}}' "$ref")"
    [[ "$arch" == "$want" ]] || die "$ref is built for $arch but this server is $want (set the DEPLOY_PLATFORM/BUILD_RUNNER repo variables)"
  done
  if [[ "$DIGEST_SOURCE" == ci ]]; then
    mkdir -p "$DIGEST_DIR"
    printf '%s\n' "$IMAGE_DIGESTS" | atomic_write "$rec"
  fi
  ok "images present, built from $RELEASE_SHA, architecture $want${IMAGE_DIGESTS:+, pinned by digest}"
}

# The frontend bakes NEXT_PUBLIC_* values in at BUILD time. They must equal what the server's .env says, or
# the shop silently talks to the wrong API / Stripe key. CI stores sha256(value) in image labels.
verify_frontend_build_config() {
  local pairs=(
    "NEXT_PUBLIC_API_BASE_URL:landars.cfg.api_base_url"
    "URL_BASE:landars.cfg.url_base"
    "STRIPE_PUBLISHABLE_KEY:landars.cfg.stripe_publishable_key"
    "NEXT_PUBLIC_SUPPORT_PHONE:landars.cfg.support_phone"
    "NEXT_PUBLIC_SUPPORT_EMAIL:landars.cfg.support_email"
  ) p var label want have bad=0
  for p in "${pairs[@]}"; do
    var="${p%%:*}"; label="${p##*:}"
    # Compose-parsed .env value, as seen inside the new backend container (same parser as production).
    have="$(docker exec "landars-backend-$NEW_SLOT" printenv "$var" 2>/dev/null || true)"
    want="$(docker image inspect -f "{{index .Config.Labels \"$label\"}}" "$FRONTEND_IMAGE:$RELEASE_SHA")"
    if [[ -z "$want" ]]; then die "frontend image has no '$label' label - not built by the CI pipeline"; fi
    if [[ "$(sha256_of "$have")" != "$want" ]]; then
      warn "frontend was built with a different $var than the server .env has"
      bad=1
    fi
  done
  (( bad == 0 )) || die "frontend build-time config differs from the server .env. Fix the matching GitHub repository variable(s) (NEXT_PUBLIC_API_BASE_URL, URL_BASE, STRIPE_PUBLISHABLE_KEY, NEXT_PUBLIC_SUPPORT_PHONE, NEXT_PUBLIC_SUPPORT_EMAIL) and re-run."
  ok "frontend build-time config matches the server .env"
}

# ------------------------------------------------------------------ database backup (read-only on the DB)
backup_database() {
  mkdir -p "$BACKUP_DIR"; chmod 700 "$BACKUP_DIR"
  local out size need free stamp
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  out="$BACKUP_DIR/pre_${stamp}_$(short_sha "$RELEASE_SHA").dump"
  size="$(pg_exec 'select pg_database_size(current_database())')"
  need=$(( size / 1024 / 1024 + 200 )); free="$(df -Pm "$BACKUP_DIR" | awk 'NR==2{print $4}')"
  (( free > need )) || die "not enough disk for a database dump (need ~${need}MB, have ${free}MB)"
  log "dumping database ($((size / 1024 / 1024))MB) -> $(basename "$out")"
  if ! tmo 3600 docker exec "$PG_CID" sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -h localhost -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' >"$out"; then
    rm -f "$out"; die "pg_dump failed - not deploying without a backup"
  fi
  chmod 600 "$out"
  [[ "$(wc -c <"$out")" -gt 1024 ]] || { rm -f "$out"; die "database dump is suspiciously small"; }
  docker exec -i "$PG_CID" pg_restore --list <"$out" >/dev/null || { rm -f "$out"; die "database dump failed verification (pg_restore --list)"; }
  ok "backup verified: $(basename "$out") ($(( $(wc -c <"$out") / 1024 / 1024 ))MB)"
  # retention: keep the newest N dumps of OUR naming only
  # shellcheck disable=SC2012
  ls -1t "$BACKUP_DIR"/pre_*.dump 2>/dev/null | tail -n +$((KEEP_BACKUPS + 1)) | while read -r f; do rm -f -- "$f"; done
}

# ------------------------------------------------------------------ the new slot
cleanup_slot_leftovers() { # leftovers of a previous failed attempt in the IDLE slot only
  local slot=$1 ids
  [[ "$slot" != "$OLD_SLOT" ]] || die "internal error: refusing to clean the live slot"
  ids="$(project_containers "landars-$slot")"
  if [[ -n "$ids" ]]; then
    warn "removing leftover containers of idle slot $slot"
    # shellcheck disable=SC2086
    stop_rm 30 $ids
  fi
}

# Static files live on ONE volume shared by both versions (nginx serves /static/ from it). collectstatic never runs
# with --clear, so the old version's hashed files stay. Its manifest (staticfiles.json) is a single file, though:
# a gunicorn worker of the OLD version that restarts (max-requests) re-reads it, and if the new manifest lacked a
# name the old templates use, {% static %} would raise -> 500. So the manifests are MERGED: every name the old
# version knew stays resolvable, new names are added, and for a name both know the new hashed file wins.
refresh_static() {
  log "refreshing shared static files (additive; the live version's files and manifest entries are kept)"
  dc_slot "$NEW_SLOT" run --rm -T --no-deps --user 0:0 "backend-$NEW_SLOT" sh -ec '
    m=/backend/static/staticfiles.json
    if [ -f "$m" ]; then cp -p "$m" /tmp/prev-manifest.json; fi
    python manage.py collectstatic --noinput >/dev/null
    if [ -f /tmp/prev-manifest.json ] && [ -f "$m" ]; then
      python - "$m" /tmp/prev-manifest.json <<"PY"
import json, os, sys
new_path, prev_path = sys.argv[1], sys.argv[2]
new, prev = json.load(open(new_path)), json.load(open(prev_path))
old_only = set(prev.get("paths", {})) - set(new.get("paths", {}))
paths = dict(prev.get("paths", {}))
paths.update(new.get("paths", {}))
new["paths"] = paths
tmp = new_path + ".merge"
with open(tmp, "w") as f:
    json.dump(new, f)
os.replace(tmp, new_path)
print("    static manifest merged: %d names, %d kept only for the live version" % (len(paths), len(old_only)))
PY
    fi
    chown -R django:django /backend/static' \
    || die "collectstatic failed"
}

start_web_tier() {
  log "starting backend + frontend of slot $NEW_SLOT next to the live version"
  dc_slot "$NEW_SLOT" up -d --no-deps "backend-$NEW_SLOT" "frontend-$NEW_SLOT" || die "could not start slot $NEW_SLOT"
  wait_healthy "landars-backend-$NEW_SLOT" 240 || { docker logs --tail 40 "landars-backend-$NEW_SLOT" 2>&1 || true; die "new backend did not become healthy"; }
  wait_healthy "landars-frontend-$NEW_SLOT" 300 || { docker logs --tail 40 "landars-frontend-$NEW_SLOT" 2>&1 || true; die "new frontend did not become healthy"; }
  ok "new backend and frontend are healthy"
}

run_migrations() {
  local out rc=0
  log "checking pending migrations"
  out="$(dc_slot "$NEW_SLOT" run --rm -T --no-deps -v "$DEPLOY_HOME/guard_migrations.py:/tmp/guard_migrations.py:ro" \
        "backend-$NEW_SLOT" python /tmp/guard_migrations.py 2>&1)" || rc=$?
  printf '%s\n' "$out" | grep -E '^(pending|BREAKING|breaking_migrations|guard_error)' | sed 's/^/    /' || true
  if (( rc == 3 )); then
    if (( ALLOW_BREAKING )); then
      warn "breaking migrations allowed explicitly: the OLD version may error until traffic is switched (~1-2 min). Deploy in a quiet hour."
    else
      die "pending migrations would break the version that is serving traffic right now (see BREAKING lines). Split them into two releases (add new -> deploy -> remove old), or re-run with allow_breaking_migrations=true."
    fi
  elif (( rc != 0 )); then
    printf '%s\n' "$out" | tail -20
    die "migration guard could not run (exit $rc)"
  fi
  log "applying migrations"
  dc_slot "$NEW_SLOT" run --rm -T --no-deps "backend-$NEW_SLOT" python manage.py migrate --noinput || die "migrate failed (the live version is untouched)"
  ok "migrations applied"
}

# ------------------------------------------------------------------ probes
smoke_new_slot() {
  local s
  s="$(docker exec "landars-backend-$NEW_SLOT" python -c "
import urllib.request,urllib.error
def get(p):
    r=urllib.request.Request('http://127.0.0.1:8000'+p,headers={'Host':'backend-$NEW_SLOT:8000','X-Forwarded-Proto':'https'})
    try: return urllib.request.urlopen(r,timeout=20).status
    except urllib.error.HTTPError as e: return e.code
print(get('/health/'), get('/health/comprehensive/'), get('/api/categories/'))
" 2>&1)" || die "backend smoke test could not run: $s"
  log "backend  /health/ /health/comprehensive/ /api/categories/ -> $s"
  [[ "$s" == "200 200 200" ]] || { [[ "$s" == "200 "*" 200" ]] && warn "comprehensive health check answered ${s#200 }" || die "backend smoke test failed ($s)"; }

  docker exec "landars-frontend-$NEW_SLOT" wget -q -O /dev/null --tries=1 --timeout=20 http://127.0.0.1:3000/ \
    || die "frontend smoke test failed (GET / )"
  docker exec "landars-frontend-$NEW_SLOT" wget -q -O /dev/null --tries=1 --timeout=20 --header "Host: backend-$NEW_SLOT:8000" "http://backend-$NEW_SLOT:8000/health/" \
    || die "frontend cannot reach its backend (backend-$NEW_SLOT:8000)"
  ok "frontend serves / and reaches backend-$NEW_SLOT"

  dc_slot "$NEW_SLOT" run --rm -T --no-deps "backend-$NEW_SLOT" python -c "
import os; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'backend.settings')
import django; django.setup()
from backend.celery import app
app.loader.import_default_modules()
n=[t for t in app.tasks if not t.startswith('celery.')]
print('celery_tasks=%d' % len(n))
" || die "Celery tasks failed to import in the new image"
  ok "Celery task modules import cleanly"
}

# A worker's first request is slow (imports, DB connection, caches). Nobody should pay that price: send enough
# concurrent traffic to the NEW version, before it receives customers, that every gunicorn worker/thread and the
# Next.js server have already served real pages.
warm_new_slot() {
  log "warming every worker of slot $NEW_SLOT (no customer traffic yet)"
  # -i: the script travels on stdin (without it python would run an empty program and "succeed")
  docker exec -i "landars-backend-$NEW_SLOT" python - "$NEW_SLOT" <<'PY' || die "warm-up of the new backend failed (5xx answers)"
import sys, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
slot = sys.argv[1]
def get(path):
    t = time.time()
    req = urllib.request.Request("http://127.0.0.1:8000" + path,
                                 headers={"Host": f"backend-{slot}:8000", "X-Forwarded-Proto": "https"})
    try:
        code = urllib.request.urlopen(req, timeout=90).status
    except urllib.error.HTTPError as e:
        code = e.code
    return code, time.time() - t
paths = ["/health/", "/api/categories/", "/api/products/", "/api/holiday-events/"] * 9
# 6 at a time: enough that every gunicorn worker serves several pages, gentle enough not to starve the live version
with ThreadPoolExecutor(6) as ex:
    res = list(ex.map(get, paths))
bad = [c for c, _ in res if c >= 500]
print(f"  backend: {len(res)} requests, 5xx={len(bad)}, slowest {max(t for _, t in res):.2f}s")
sys.exit(1 if bad else 0)
PY
  docker exec "landars-frontend-$NEW_SLOT" sh -c 'for i in 1 2 3 4; do wget -q -O /dev/null --tries=1 --timeout=90 http://127.0.0.1:3000/ & done; wait' \
    || die "warm-up of the new frontend failed"
  ok "workers warmed"
}

# --- through nginx (the real path a customer takes)
VERIFY_HOST=""
PROBE_CODE=""; PROBE_RELEASE=""
probe() { # probe <path>  -> sets PROBE_CODE / PROBE_RELEASE
  local hdr; hdr="$(mktemp)"
  PROBE_CODE="$(curl -sk --max-time 15 -o /dev/null -D "$hdr" -w '%{http_code}' \
      --connect-to "$VERIFY_HOST:$HTTPS_PORT:$VERIFY_ADDR:$HTTPS_PORT" "https://$VERIFY_HOST:$HTTPS_PORT$1" 2>/dev/null || true)"
  PROBE_RELEASE="$(tr -d '\r' <"$hdr" | awk 'tolower($1)=="x-release:"{print $2}' | head -1)"
  rm -f "$hdr"
}

verify_via_nginx() { # <expected release id>
  local want=$1 path ok_all=1
  for _ in $(seq 1 30); do   # reload is near-instant; allow slow disks
    probe /health/
    [[ "$PROBE_CODE" == 200 && "$PROBE_RELEASE" == "$want" ]] && break
    sleep 1
  done
  [[ "$PROBE_CODE" == 200 && "$PROBE_RELEASE" == "$want" ]] || { warn "nginx did not start answering as release $want (code=$PROBE_CODE release='$PROBE_RELEASE')"; return 1; }
  local t
  for path in / /api/categories/ /static/staticfiles.json; do
    # 429 is nginx's rate limit (this check shares the per-IP bucket with anything else on the host), not an answer
    # of the release: wait for the bucket to refill instead of rolling back a healthy version.
    for t in 1 2 3 4 5 6; do probe "$path"; [[ "$PROBE_CODE" == 429 ]] || break; sleep 1; done
    if [[ "$PROBE_CODE" =~ ^(200|301|302|307|308)$ ]]; then log "via nginx: $path -> $PROBE_CODE"; else warn "via nginx: $path -> $PROBE_CODE"; ok_all=0; fi
  done
  (( ok_all ))
}

# ------------------------------------------------------------------ edge (nginx)
# nginx's configuration does NOT come from the running container's image: /etc/nginx is the host directory
# $EDGE_CONF, mounted into the container. Each release extracts its nginx image's /etc/nginx into $EDGE_STAGE and,
# at the traffic switch, copies it over $EDGE_CONF together with the new upstream, checks it with `nginx -t` and
# reloads: a config change goes live with zero dropped connections, at the same moment as the new application.
# The container is recreated only when the nginx BINARY (nginx -V) or the container spec (edge.yml) changes. That
# costs a 2-5 s blip on 80/443, so it is refused unless the release runs with --allow-nginx-restart.

write_upstream() { # <slot> <release-sha>
  mkdir -p "$ACTIVE_DIR"
  atomic_write "$ACTIVE_DIR/upstream.conf" <<EOT
# Managed by deploy/deploy.sh - do not edit. Slot: $1
set \$backend_host backend-$1:8000;
set \$frontend_host frontend-$1:3000;
set \$release_id $(short_sha "$2");
EOT
  chmod 644 "$ACTIVE_DIR/upstream.conf"
}

reload_nginx() {
  docker exec "$NGINX_CONTAINER" nginx -t >/dev/null 2>&1 || { docker exec "$NGINX_CONTAINER" nginx -t 2>&1 | tail -5; return 1; }
  docker exec "$NGINX_CONTAINER" nginx -s reload
}

edge_rm() { # delete one of OUR scratch directories under $EDGE_DIR, nothing else
  [[ -n "$1" && "$1" == "$EDGE_DIR/"* && "$1" != *..* ]] || die "internal error: refusing to delete '$1'"
  rm -rf -- "$1"   # edge-scratch-only
}

edge_spec_hash() { sha256_of "$(grep -vE '^[[:space:]]*#' "$DEPLOY_HOME/compose/edge.yml")"; }

# One line per file/symlink of an nginx config tree (runtime-generated dirs ignored): equal output = same config.
conf_fingerprint() {
  ( cd "$1" && find . \( -type f -o -type l \) | grep -vE '^\./(localhost-tls|active)(/|$)' | LC_ALL=C sort |
    while IFS= read -r f; do
      if [[ -L "$f" ]]; then printf '%s -> %s\n' "$f" "$(readlink "$f")"; else printf '%s %s\n' "$f" "$(sha256_file "$f")"; fi
    done )
}

# Make <dst> identical to <src>, except the runtime mount points (localhost-tls/, active/), which belong to Docker.
# tar replaces each file by a new inode (never rewrites one in place) and keeps symlinks as symlinks.
mirror_conf() { # <src> <dst>
  local src=$1 dst=$2 f
  mkdir -p "$dst"
  while IFS= read -r f; do   # files the new config no longer has
    if [[ ! -e "$src/$f" && ! -L "$src/$f" ]]; then rm -f -- "${dst:?}/$f"; fi
  done < <(cd "$dst" && find . \( -type f -o -type l \) | grep -vE '^\./(localhost-tls|active)(/|$)')
  ( cd "$src" && tar -cf - --exclude=./localhost-tls --exclude=./active . ) | ( cd "$dst" && tar -xf - --no-same-owner )
  mkdir -p "$dst/active" "$dst/localhost-tls"   # mount points must exist: the config dir is mounted read-only
}

# Extract the new image's /etc/nginx into $EDGE_STAGE (the image's default upstream and no runtime files).
stage_edge_conf() {
  local cid
  [[ ! -e "$EDGE_STAGE" ]] || edge_rm "$EDGE_STAGE"
  mkdir -p "$EDGE_STAGE"
  cid="$(docker create "$NGINX_IMAGE:$RELEASE_SHA")"
  if ! docker cp "$cid:/etc/nginx/." "$EDGE_STAGE/" >/dev/null; then docker rm "$cid" >/dev/null 2>&1 || true; die "could not extract the nginx configuration from the new image"; fi
  docker rm "$cid" >/dev/null
  rm -f -- "$EDGE_STAGE/active/upstream.conf"
  mkdir -p "$EDGE_STAGE/active" "$EDGE_STAGE/localhost-tls"
}

# nginx -t of <image> with the config dir <conf> and the real mounts, without touching ports (the entrypoint's
# throwaway localhost certificate goes to a tmpfs, like in the real container).
nginx_conf_test() { # <image> <conf-dir>
  docker run --rm -v "$2:/etc/nginx:ro" --tmpfs /etc/nginx/localhost-tls -v "$CERTS_DIR:/etc/ssl/landarsfood:ro" \
     -v "$STATIC_VOLUME:/backend/static:ro" -v "$ACTIVE_DIR:/etc/nginx/active:ro" \
     -v "$NEXT_STATIC_DIR:/srv/next/_next/static:ro" "$1" nginx -t >/dev/null 2>&1
}

running_nginx_tag() { local i; i="$(cinfo '{{.Config.Image}}' "$NGINX_CONTAINER")"; printf '%s' "${i##*:}"; }

# A managed nginx created by an earlier version of this tool has its configuration inside the image, not in
# $EDGE_CONF. Seed the directory with exactly what that nginx runs now: the comparison below then works as usual,
# and the container (whose spec no longer matches edge.yml) is recreated only with --allow-nginx-restart.
seed_edge_conf() {
  local seed="$EDGE_DIR/seed"
  [[ ! -e "$seed" ]] || edge_rm "$seed"
  mkdir -p "$seed"
  docker cp "$NGINX_CONTAINER:/etc/nginx/." "$seed/" >/dev/null || { edge_rm "$seed"; die "could not read the configuration of the running nginx"; }
  mirror_conf "$seed" "$EDGE_CONF"
  edge_rm "$seed"
  warn "seeded $EDGE_CONF from the running nginx (it was created before the configuration moved to the host)"
}

# Step 2 - decide (before anything changes) what this release does to nginx.
EDGE_RECREATE=0; EDGE_CONF_CHANGED=0; EDGE_CONF_SWAPPED=0
plan_edge() {
  stage_edge_conf
  [[ "$MODE" == steady ]] || return 0
  [[ -d "$EDGE_CONF" ]] || seed_edge_conf
  local cur new spec
  cur="$(docker exec "$NGINX_CONTAINER" nginx -V 2>&1)"
  new="$(docker run --rm --entrypoint nginx "$NGINX_IMAGE:$RELEASE_SHA" -V 2>&1)"
  spec="$(cinfo '{{index .Config.Labels "landars.edge_spec"}}' "$NGINX_CONTAINER")"
  if [[ "$cur" != "$new" || "$spec" != "$EDGE_SPEC" ]]; then
    EDGE_RECREATE=1
    (( ALLOW_NGINX_RESTART )) || die "this release changes the nginx $([[ "$cur" != "$new" ]] && echo binary || echo container spec) - the nginx container must be recreated, which interrupts the site for 2-5 seconds. Nothing was changed. Re-run in a quiet hour with allow_nginx_restart=true (--allow-nginx-restart)."
    warn "nginx binary/container spec changed: nginx will be recreated (2-5 s blip on 80/443, allowed explicitly)"
  fi
  if [[ "$(conf_fingerprint "$EDGE_STAGE")" != "$(conf_fingerprint "$EDGE_CONF")" ]]; then
    nginx_conf_test "$NGINX_IMAGE:$RELEASE_SHA" "$EDGE_STAGE" || die "the new nginx configuration fails nginx -t - nothing was changed"
    EDGE_CONF_CHANGED=1; log "nginx configuration changed (passes nginx -t): it goes live with the traffic switch (reload, no restart)"
  else
    log "nginx configuration unchanged"
  fi
}

# Step 4 (only with --allow-nginx-restart): new nginx binary/spec, CURRENT config. The new config still switches
# together with the traffic in step 7.
recreate_edge() {
  local prev_tag; prev_tag="$(running_nginx_tag)"
  nginx_conf_test "$NGINX_IMAGE:$RELEASE_SHA" "$EDGE_CONF" || die "the new nginx binary rejects the current configuration - nothing was changed"
  NGINX_TAG="$RELEASE_SHA"; export_compose_env
  if ! dc_edge up -d --no-deps --force-recreate nginx >/dev/null || ! wait_healthy "$NGINX_CONTAINER" 60; then
    warn "new nginx did not come up - restoring the previous one ($prev_tag)"
    NGINX_TAG="$prev_tag"; export_compose_env
    dc_edge up -d --no-deps --force-recreate nginx >/dev/null || true
    wait_healthy "$NGINX_CONTAINER" 60 || true
    die "nginx update failed and was reverted"
  fi
  ok "nginx recreated on the new image"
}

# Step 7 (steady): new upstream + (if changed) new config, ONE reload.
switch_edge() { # <slot> <sha>
  write_upstream "$1" "$2"
  if (( EDGE_CONF_CHANGED )); then
    [[ ! -e "$EDGE_PREV" ]] || edge_rm "$EDGE_PREV"
    mirror_conf "$EDGE_CONF" "$EDGE_PREV"
    EDGE_CONF_SWAPPED=1
    mirror_conf "$EDGE_STAGE" "$EDGE_CONF"
  fi
  reload_nginx
}

# Bootstrap: the old single-compose nginx has no switchable upstream and holds ports 80/443.
replace_legacy_nginx() {
  PREV_NGINX_CID="$(docker ps -q --filter "label=com.docker.compose.project=$INFRA_PROJECT" --filter "label=com.docker.compose.service=nginx" | head -1)"
  [[ -n "$PREV_NGINX_CID" ]] || die "legacy nginx container not found"
  if container_exists "$NGINX_CONTAINER" && [[ "$(cinfo '{{index .Config.Labels "landars.managed"}}' "$NGINX_CONTAINER")" != true ]]; then
    die "a container named '$NGINX_CONTAINER' already exists and is not managed by this tool"
  fi
  local legacy_name; legacy_name="$(cinfo '{{.Name}}' "$PREV_NGINX_CID")"; legacy_name="${legacy_name#/}"

  mirror_conf "$EDGE_STAGE" "$EDGE_CONF"
  nginx_conf_test "$NGINX_IMAGE:$RELEASE_SHA" "$EDGE_CONF" || die "the new nginx configuration fails its test - nothing was changed"
  NGINX_TAG="$RELEASE_SHA"; export_compose_env
  # a leftover (never-started) managed container from an earlier failed attempt would block the name
  if container_exists "$NGINX_CONTAINER"; then docker rm -f "$NGINX_CONTAINER" >/dev/null 2>&1 || true; fi
  dc_edge create nginx >/dev/null || die "could not create the new nginx container"   # pre-create: start is then instant

  warn "switching nginx to the managed container (2-5 second blip, once)"
  docker stop -t 10 "$PREV_NGINX_CID" >/dev/null
  docker rename "$PREV_NGINX_CID" "${legacy_name}.old"
  if dc_edge up -d --no-deps nginx >/dev/null && wait_healthy "$NGINX_CONTAINER" 60; then
    ok "managed nginx is up"
  else
    warn "managed nginx failed - restoring the previous nginx container"
    docker rm -f "$NGINX_CONTAINER" >/dev/null 2>&1 || true
    docker rename "${legacy_name}.old" "$legacy_name"
    docker start "$legacy_name" >/dev/null
    die "bootstrap nginx switch failed; the old nginx was restored"
  fi
}

restore_legacy_nginx() {
  [[ -n "$PREV_NGINX_CID" ]] || return 0
  warn "restoring the old nginx container"
  docker rm -f "$NGINX_CONTAINER" >/dev/null 2>&1 || true
  local n; n="$(cinfo '{{.Name}}' "$PREV_NGINX_CID" 2>/dev/null || true)"; n="${n#/}"
  [[ "$n" == *.old ]] && docker rename "$n" "${n%.old}" || true
  docker start "$PREV_NGINX_CID" >/dev/null 2>&1 || true
}

# ------------------------------------------------------------------ workers
old_workers() { # containers of the old tier that run Celery
  if [[ "$OLD_SLOT" == legacy ]]; then
    local s; for s in celery-beat celery celery-email; do project_containers "$INFRA_PROJECT" "$s"; done
  else
    local s; for s in celery-beat celery celery-email; do docker ps -aq --filter "name=^landars-$s-$OLD_SLOT\$"; done
  fi
}
old_web() {
  if [[ "$OLD_SLOT" == legacy ]]; then
    local s; for s in backend frontend-marketplace; do project_containers "$INFRA_PROJECT" "$s"; done
  else
    docker ps -aq --filter "name=^landars-backend-$OLD_SLOT\$" --filter "name=^landars-frontend-$OLD_SLOT\$"
  fi
}

swap_workers() {
  local ids; ids="$(old_workers | tr '\n' ' ')"
  log "stopping old Celery beat/workers (warm shutdown: running tasks finish; queued tasks wait in Redis)"
  # beat first, so nothing new is scheduled while the workers drain
  # shellcheck disable=SC2086
  [[ -z "$ids" ]] || docker stop -t 100 $ids >/dev/null 2>&1 || true
  log "starting Celery beat/workers of slot $NEW_SLOT"
  dc_slot "$NEW_SLOT" up -d --no-deps "celery-$NEW_SLOT" "celery-email-$NEW_SLOT" "celery-beat-$NEW_SLOT" >/dev/null || return 1
  local c t ready logs
  for c in "celery-$NEW_SLOT" "celery-email-$NEW_SLOT"; do
    ready=0
    for t in $(seq 1 30); do
      logs="$(docker logs "landars-$c" 2>&1 || true)"
      [[ "$logs" == *" ready."* ]] && { ready=1; break; }
      [[ "$(container_state "landars-$c")" == running ]] || break
      sleep 3
    done
    (( ready )) || { docker logs --tail 30 "landars-$c" 2>&1 || true; warn "$c did not report ready"; return 1; }
  done
  [[ "$(container_state "landars-celery-beat-$NEW_SLOT")" == running ]] || { warn "celery beat is not running"; return 1; }
  ok "new Celery workers and beat are running"
}

prepare_beat_volume() {
  if ! docker volume inspect "$BEAT_VOLUME" >/dev/null 2>&1; then
    docker volume create --label landars.managed=true "$BEAT_VOLUME" >/dev/null
    log "created $BEAT_VOLUME (Celery beat schedule; not data)"
  fi
  docker run --rm --user 0:0 -v "$BEAT_VOLUME:/beat" --entrypoint sh "$BACKEND_IMAGE:$RELEASE_SHA" -c 'chown django:django /beat' \
    || die "could not prepare the Celery beat schedule volume"
}

# The Next.js assets of this release join those of recent releases in $NEXT_STATIC_DIR (nginx serves /_next/static/
# from there first). New files are written under a temporary name and renamed, existing ones (same content-hashed
# name = same bytes) are only touched, so nginx never serves a half-written file. Files no release has shipped
# for 30 days expire.
publish_next_static() {
  mkdir -p "$NEXT_STATIC_DIR"
  docker run --rm --user "$(id -u):$(id -g)" -v "$NEXT_STATIC_DIR:/out" --entrypoint sh "$FRONTEND_IMAGE:$RELEASE_SHA" -ec '
    cd /app/.next/static
    find . -type f | while IFS= read -r f; do
      d="/out/$f"
      if [ -e "$d" ]; then touch "$d"; else mkdir -p "$(dirname "$d")"; cp "$f" "$d.tmp.$$"; mv -f "$d.tmp.$$" "$d"; fi
    done
    find /out -type f -mtime +30 -delete
    echo "    next.js assets: $(find . -type f | wc -l) from this release, $(find /out -type f | wc -l) kept in total"' \
    || die "could not publish the Next.js assets of the new frontend"
}

# ------------------------------------------------------------------ failure handling
revert_to_old() {
  warn "reverting to the previous version"
  local ids
  # Order matters: traffic back first, then the abandoned slot goes (its beat and workers included), and only then
  # the old workers start again. Starting them earlier would run TWO Celery beats for a moment (scheduled jobs
  # twice) and compete for CPU exactly when customers return to the old version. Tasks wait in Redis meanwhile.
  if [[ "$MODE" == bootstrap ]]; then
    restore_legacy_nginx
  else
    if (( EDGE_CONF_SWAPPED )); then mirror_conf "$EDGE_PREV" "$EDGE_CONF" || true; fi
    write_upstream "$OLD_SLOT" "$(state_get RELEASE_SHA)" || true
    reload_nginx || true
    # Same rule as on the way forward: the old nginx workers still hold connections that point at the slot
    # being abandoned; let them finish before its containers disappear.
    log "draining the abandoned version for ${DRAIN_SECONDS}s"
    sleep "$DRAIN_SECONDS"
  fi
  remove_new_slot
  ids="$(old_workers | tr '\n' ' ')"
  # shellcheck disable=SC2086
  [[ -z "$ids" ]] || docker start $ids >/dev/null 2>&1 || true
  if [[ "$MODE" == steady ]]; then
    VERIFY_HOST="${VERIFY_HOST:-localhost}"
    verify_via_nginx "$(short_sha "$(state_get RELEASE_SHA)")" && ok "old version is serving again" || warn "COULD NOT CONFIRM the old version is serving - check the site NOW"
  fi
}

remove_new_slot() {
  local ids; ids="$(project_containers "landars-$NEW_SLOT" | tr '\n' ' ')"
  # shellcheck disable=SC2086
  [[ -z "$ids" ]] || stop_rm 30 $ids
}

on_exit() {
  local rc=$?
  trap - EXIT
  if (( rc != 0 )); then
    printf '\n[%s] RELEASE FAILED (exit %s) in phase "%s"\n' "$(_ts)" "$rc" "$PHASE"
    case "$PHASE" in
      prepared) log "the live version was never touched"; remove_new_slot ;;
      switched) revert_to_old ;;
      committed) warn "release is live; only post-switch housekeeping failed" ;;
    esac
    if [[ "$PHASE" != init && -n "${STATE_DIR:-}" ]]; then   # failures of the pre-flight checks changed nothing: not history
      printf '%s %s %s failed\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${NEW_SLOT:-?}" "${RELEASE_SHA:-?}" >>"$STATE_DIR/history.log" 2>/dev/null || true
    fi
  fi
  [[ -z "$PULL_CFG" ]] || rm -rf -- "$PULL_CFG"
  if [[ -n "${RUN_EXIT_FILE:-}" ]]; then echo "$rc" >"$RUN_EXIT_FILE"; fi
  exit "$rc"
}

# After the cutover the application tier is owned by deploy.sh, not by the old compose project. A stray
# `docker compose up` in the project directory would start a SECOND copy of it (two Celery beats, a
# `collectstatic --clear` over the shared static volume, a second nginx fighting for the ports). A server-side
# override file (untracked, auto-loaded by compose) parks those services behind a profile nobody enables.
write_compose_override() {
  local f="$PROJECT_PATH/docker-compose.override.yml"
  if [[ -e "$f" ]]; then
    warn "$f already exists - not touching it. Make sure it disables the app services of docker-compose.yml (see docs/CICD_RUNBOOK.md)."
    return 0
  fi
  atomic_write "$f" <<'EOF'
# Written by deploy/deploy.sh at the blue/green cutover. NOT in git (server only).
# The application tier (backend, frontend, celery*, nginx) is now released by deploy/deploy.sh; only postgres and
# redis still come from this project. These profiles stop a stray `docker compose up` from starting a second
# copy of the app. Do not remove them. To use the full stack locally, run compose on your own machine.
services:
  static-init:
    profiles: ["legacy-disabled"]
  backend:
    profiles: ["legacy-disabled"]
  celery:
    profiles: ["legacy-disabled"]
  celery-email:
    profiles: ["legacy-disabled"]
  celery-beat:
    profiles: ["legacy-disabled"]
  frontend-marketplace:
    profiles: ["legacy-disabled"]
  nginx:
    profiles: ["legacy-disabled"]
EOF
  ok "wrote $f (a stray 'docker compose up' can no longer start a second copy of the app)"
}

# ------------------------------------------------------------------ housekeeping
cleanup_images() {
  local img tag n
  for img in "$BACKEND_IMAGE" "$FRONTEND_IMAGE" "$NGINX_IMAGE"; do
    n=0
    while read -r tag; do
      [[ -n "$tag" && "$tag" != "<none>" && "$tag" != latest ]] || continue
      n=$((n + 1))
      (( n > KEEP_IMAGES )) || continue
      docker image rm "$img:$tag" >/dev/null 2>&1 && log "removed old image $img:$tag" || true   # refuses if in use
    done < <(docker image ls "$img" --format '{{.Tag}}')
  done
}

# ------------------------------------------------------------------ commands
parse_release_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --sha) RELEASE_SHA="${2:-}"; shift 2 ;;
      --bootstrap) BOOTSTRAP=1; shift ;;
      --allow-breaking-migrations) ALLOW_BREAKING=1; shift ;;
      --allow-nginx-restart) ALLOW_NGINX_RESTART=1; shift ;;
      *) die "unknown argument: $1" ;;
    esac
  done
  [[ "$RELEASE_SHA" =~ ^[0-9a-f]{40}$ ]] || die "--sha must be a full 40-character commit hash"
}

cmd_run() {
  parse_release_args "$@"
  require_state_dir
  # every host directory a container mounts must exist BEFORE (Docker would create a missing one owned by root)
  mkdir -p "$STATE_DIR" "$ACTIVE_DIR" "$RUNS_DIR" "$EDGE_DIR" "$NEXT_STATIC_DIR"
  exec 9>"$STATE_DIR/deploy.lock"
  flock -n 9 || die "another release is already running"
  [[ -z "${RUN_ID:-}" ]] || echo $$ >"$RUNS_DIR/$RUN_ID.pid"
  fault_point start
  PULL_CFG="${DEPLOY_PULL_DOCKER_CONFIG:-}"
  trap on_exit EXIT
  trap 'exit 143' INT TERM HUP

  log "release $RELEASE_SHA  (bootstrap=$BOOTSTRAP allow_breaking_migrations=$ALLOW_BREAKING allow_nginx_restart=$ALLOW_NGINX_RESTART)"
  step "1/8 Checking the server"
  check_tools
  load_persisted_config
  [[ -f "$STATE_DIR/state.env" ]] || discover_from_legacy
  discover_infra
  validate_config
  audit_hazards
  detect_mode
  mkdir -p "$DB_DIR"
  export_compose_env
  render_templates
  ensure_live_workers
  [[ -f "$ACTIVE_DIR/upstream.conf" ]] || { [[ "$MODE" == bootstrap ]] || die "missing $ACTIVE_DIR/upstream.conf"; }

  step "2/8 Images"
  pull_and_verify_images
  plan_edge
  cleanup_slot_leftovers "$NEW_SLOT"

  step "3/8 Database backup"
  backup_database

  PHASE=prepared
  step "4/8 Starting the new version next to the live one"
  if (( EDGE_RECREATE )); then recreate_edge; fi
  refresh_static
  publish_next_static
  prepare_beat_volume
  start_web_tier
  VERIFY_HOST="$(docker exec "landars-backend-$NEW_SLOT" printenv URL_BASE | sed -E 's#^[a-z]+://##; s#[:/].*$##')"
  [[ -n "$VERIFY_HOST" ]] || die "URL_BASE is not set in the server .env"
  verify_frontend_build_config

  step "5/8 Migrations"
  run_migrations

  step "6/8 Smoke tests and warm-up of the new version (not yet receiving customers)"
  smoke_new_slot
  warm_new_slot

  step "7/8 Switching traffic"
  local new_rel; new_rel="$(short_sha "$RELEASE_SHA")"
  PHASE=switched
  if [[ "$MODE" == bootstrap ]]; then
    write_upstream "$NEW_SLOT" "$RELEASE_SHA"
    replace_legacy_nginx
  else
    switch_edge "$NEW_SLOT" "$RELEASE_SHA" || die "nginx rejected the new configuration"
  fi
  verify_via_nginx "$new_rel" || die "the new version failed verification through nginx"
  ok "customers are now served by release $new_rel (slot $NEW_SLOT)"
  fault_point after_switch

  step "8/8 Workers, drain, cleanup"
  swap_workers || die "new Celery workers failed to start"
  fault_point after_workers
  log "draining the old version for ${DRAIN_SECONDS}s"
  sleep "$DRAIN_SECONDS"
  PHASE=committed
  # Record the new state FIRST. If this process is killed from here on, the next release finds a consistent
  # state and simply removes whatever is left of the old version (it is the idle slot by then).
  if [[ "$MODE" == bootstrap ]]; then
    persist_config            # remembered only once the first release succeeded
    write_compose_override
  fi
  write_state "$NEW_SLOT" "$RELEASE_SHA" "$(running_nginx_tag)"
  local old_ids; old_ids="$(old_web | tr '\n' ' ') $(old_workers | tr '\n' ' ')"
  if [[ "$MODE" == bootstrap ]]; then
    old_ids="$old_ids $(project_containers "$INFRA_PROJECT" static-init | tr '\n' ' ') $PREV_NGINX_CID"
  fi
  # shellcheck disable=SC2086
  stop_rm 40 $old_ids

  local migs_after; migs_after="$(pg_exec 'select count(*) from django_migrations')"
  [[ "$migs_after" -ge "$DB_MIGRATIONS_BEFORE" ]] || warn "django_migrations went DOWN ($DB_MIGRATIONS_BEFORE -> $migs_after)!"
  ok "database intact: django_migrations $DB_MIGRATIONS_BEFORE -> $migs_after, public tables $DB_TABLES_BEFORE -> $(pg_exec "select count(*) from information_schema.tables where table_schema='public'")"
  cleanup_images
  atomic_write "$STATE_DIR/last-deploy.env" <<EOF
RELEASE_SHA=$RELEASE_SHA
RELEASE_SHORT=$new_rel
ACTIVE_SLOT=$NEW_SLOT
PUBLIC_HOST=$VERIFY_HOST
EOF
  step "DONE: release $new_rel is live in slot $NEW_SLOT"
}

cmd_status() {
  require_state_dir
  load_persisted_config
  echo "state:    $(state_get ACTIVE_SLOT) @ $(state_get RELEASE_SHA)  (previous: $(state_get PREVIOUS_SHA), deployed $(state_get DEPLOYED_AT))"
  echo "nginx:    upstream slot '$(active_slot_from_nginx)'  container $(container_state "${NGINX_CONTAINER}")"
  docker ps -a --filter "label=landars.managed=true" --format '  {{.Names}}\t{{.Status}}\t{{.Image}}'
  [[ -f "$STATE_DIR/history.log" ]] && { echo "history:"; tail -5 "$STATE_DIR/history.log" | sed 's/^/  /'; }
  return 0
}

# Replacements for the old `docker compose exec backend ...` / `docker compose logs ...` (the service no longer
# lives in the project's compose file; it is the container of whichever slot is live).
live_slot_or_die() {
  require_state_dir
  local slot; slot="$(state_get ACTIVE_SLOT)"
  [[ "$slot" == blue || "$slot" == green ]] || die "no managed release yet (run the first release with --bootstrap)"
  printf '%s' "$slot"
}

cmd_manage() { # deploy.sh manage <manage.py args...>   e.g.  manage showmigrations
  local slot t=-i; slot="$(live_slot_or_die)"; [[ -t 0 ]] && t=-it
  exec docker exec "$t" "landars-backend-$slot" python manage.py "$@"
}

cmd_logs() { # deploy.sh logs <backend|frontend|celery|celery-email|celery-beat|nginx> [docker logs args]
  local svc="${1:-}" slot; shift || true
  [[ -n "$svc" ]] || die "usage: deploy.sh logs <backend|frontend|celery|celery-email|celery-beat|nginx> [docker logs options]"
  if [[ "$svc" == nginx ]]; then load_persisted_config; exec docker logs "$@" "${NGINX_CONTAINER:-landars-nginx}"; fi
  slot="$(live_slot_or_die)"
  exec docker logs "$@" "landars-$svc-$slot"
}

# Read-only audit. Prints only structural facts (it runs in a PUBLIC CI log): never env values or secrets.
cmd_preflight() {
  require_state_dir
  step "Read-only server audit (changes nothing)"
  check_tools
  log "docker $(docker version -f '{{.Server.Version}}')  compose $(docker compose version --short)  arch $(docker version -f '{{.Server.Arch}}')  kernel $(uname -r)"
  log "memory available: $(awk '/MemAvailable/{printf "%d MB", $2/1024}' /proc/meminfo)   disk free (docker root): $(df -Ph "$(docker info -f '{{.DockerRootDir}}')" | awk 'NR==2{print $4}')"
  load_persisted_config
  if [[ -f "$STATE_DIR/state.env" ]]; then log "managed layout present"; cmd_status; else log "no managed layout yet: first release needs --bootstrap"; discover_from_legacy; fi
  discover_infra
  validate_config
  audit_hazards
  log "legacy/managed containers:"; docker ps -a --filter "label=com.docker.compose.project=$INFRA_PROJECT" --format '    {{.Label "com.docker.compose.service"}}\t{{.Status}}\t{{.Image}}'
  log "compose project dir: $(cinfo '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$PG_CID")"
  log "mounts: static=$STATIC_VOLUME media=$MEDIA_VOLUME db_dir=$DB_DIR certs=$CERTS_DIR network=$INFRA_NETWORK ports=$HTTP_PORT/$HTTPS_PORT"
  local bk var
  bk="$(docker ps -q --filter "label=com.docker.compose.service=backend" --filter "label=com.docker.compose.project=$INFRA_PROJECT" | head -1)"
  [[ -n "$bk" ]] || bk="$(docker ps -q --filter "label=landars.role=web" --filter "name=landars-backend-" | head -1)"
  if [[ -n "$bk" ]]; then
    for var in URL_BASE NEXT_PUBLIC_API_BASE_URL STRIPE_PUBLISHABLE_KEY NEXT_SERVER_ACTIONS_ENCRYPTION_KEY ALLOWED_HOSTS REDIS_PASSWORD SECRET_KEY; do
      if [[ -n "$(docker exec "$bk" printenv "$var" 2>/dev/null)" ]]; then log "  .env $var: set"; else warn ".env $var: MISSING or empty"; fi
    done
    log "  public URL_BASE: $(docker exec "$bk" printenv URL_BASE 2>/dev/null || echo '?')"
    log "  public NEXT_PUBLIC_API_BASE_URL: $(docker exec "$bk" printenv NEXT_PUBLIC_API_BASE_URL 2>/dev/null || echo '?')"
  fi
  # Is the database reachable by password guessing from the internet? (db-harden.sh status is read-only)
  bash "$SELF_DIR/db-harden.sh" status || warn "Postgres exposure needs attention (see the line above and docs/CICD_RUNBOOK.md)"
  step "Audit finished: nothing was changed"
}

cmd_launch() {
  parse_release_args "$@"
  require_state_dir
  mkdir -p "$RUNS_DIR"
  local id log pull_cfg="" token=""
  id="$(date -u +%Y%m%dT%H%M%SZ)-$(short_sha "$RELEASE_SHA")"; log="$RUNS_DIR/$id.log"
  if [[ ! -t 0 ]]; then IFS= read -r token || true; fi
  if [[ -n "$token" && -n "${DOCKERHUB_USERNAME:-}" ]]; then
    pull_cfg="$(mktemp -d "$STATE_DIR/.docker-cfg.XXXXXX")"
    if ! printf '%s' "$token" | DOCKER_CONFIG="$pull_cfg" docker login -u "$DOCKERHUB_USERNAME" --password-stdin >/dev/null 2>&1; then
      rm -rf "$pull_cfg"; pull_cfg=""
      echo "WARNING: docker login failed - the pull will be anonymous (fine for public images, it will fail loudly for private ones)"
    fi
  fi
  : >"$log"
  local args=(run --sha "$RELEASE_SHA"); (( BOOTSTRAP )) && args+=(--bootstrap); (( ALLOW_BREAKING )) && args+=(--allow-breaking-migrations); (( ALLOW_NGINX_RESTART )) && args+=(--allow-nginx-restart)
  # setsid + nohup: the release must survive the SSH session (and the CI runner) disappearing.
  echo "$id" >"$RUNS_DIR/LATEST"
  RUN_ID="$id" RUN_EXIT_FILE="$RUNS_DIR/$id.exit" DEPLOY_PULL_DOCKER_CONFIG="$pull_cfg" PROJECT_PATH="$PROJECT_PATH" STATE_DIR="$STATE_DIR" \
    setsid nohup bash "$SELF_DIR/deploy.sh" "${args[@]}" >>"$log" 2>&1 </dev/null &
  echo "RUN_ID=$id"
}

cmd_follow() {
  require_state_dir
  local id="${1:-}"; [[ -n "$id" ]] || id="$(cat "$RUNS_DIR/LATEST" 2>/dev/null || true)"
  [[ -n "$id" && -f "$RUNS_DIR/$id.log" ]] || die "no such run: '$id'"
  local log="$RUNS_DIR/$id.log" exitf="$RUNS_DIR/$id.exit" pidf="$RUNS_DIR/$id.pid" pid waited=0
  tail -n +1 -f "$log" & local tp=$!
  # shellcheck disable=SC2064
  trap "kill $tp 2>/dev/null || true" EXIT
  while [[ ! -s "$exitf" ]]; do
    pid="$(cat "$pidf" 2>/dev/null || true)"
    if [[ -z "$pid" ]]; then
      waited=$((waited + 2)); (( waited < 30 )) || { echo "release process never started" >&2; exit 98; }
    elif ! kill -0 "$pid" 2>/dev/null; then
      sleep 3; [[ -s "$exitf" ]] || { echo "release process died without a result" >&2; exit 97; }
    fi
    sleep 2
  done
  sleep 2; kill "$tp" 2>/dev/null || true
  exit "$(cat "$exitf")"
}

main() {
  local cmd="${1:-}"; shift || true
  case "$cmd" in
    run) RUN_EXIT_FILE="${RUN_EXIT_FILE:-}"; cmd_run "$@" ;;
    launch) cmd_launch "$@" ;;
    follow) cmd_follow "$@" ;;
    status) cmd_status ;;
    preflight) cmd_preflight ;;
    manage) cmd_manage "$@" ;;
    logs) cmd_logs "$@" ;;
    *) sed -n '2,15p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 2 ;;
  esac
}
main "$@"
