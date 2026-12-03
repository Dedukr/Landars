#!/usr/bin/env bash
# Shared helpers for deploy.sh. Sourced, never executed.
#
# SAFETY CONTRACT (enforced by deploy/tests/lint.sh in CI, please keep it true):
#   deploy tooling never runs `docker compose down`, `docker volume rm|prune`, `docker system prune`,
#   `docker network rm|prune`, `docker rm -v`, `docker compose ... -v/--volumes`, or any DROP/TRUNCATE.
#   Containers of the application tier are removed with a plain `docker rm`; data containers
#   (postgres, redis) are only ever *read from*.

# ---------------------------------------------------------------- logging
_ts() { date -u +%H:%M:%S; }
log()  { printf '[%s] %s\n' "$(_ts)" "$*"; }
step() { printf '\n[%s] ==> %s\n' "$(_ts)" "$*"; }
warn() { printf '[%s] WARNING: %s\n' "$(_ts)" "$*"; }
ok()   { printf '[%s]   ok: %s\n' "$(_ts)" "$*"; }
die()  { printf '[%s] ERROR: %s\n' "$(_ts)" "$*" >&2; exit 1; }

# ---------------------------------------------------------------- generic
need_cmd() { command -v "$1" >/dev/null 2>&1 || die "required command not found on the server: $1"; }

sha256_of() { # sha256 of a string, no trailing newline
  if command -v sha256sum >/dev/null 2>&1; then printf '%s' "$1" | sha256sum | cut -d' ' -f1
  else printf '%s' "$1" | shasum -a 256 | cut -d' ' -f1; fi
}

sha256_file() { # sha256 of a file's content
  if command -v sha256sum >/dev/null 2>&1; then sha256sum <"$1" | cut -d' ' -f1
  else shasum -a 256 <"$1" | cut -d' ' -f1; fi
}

# Run a command with a time limit when `timeout` exists (it does on every Linux server).
tmo() { local secs=$1; shift; if command -v timeout >/dev/null 2>&1; then timeout "$secs" "$@"; else "$@"; fi; }

# ---------------------------------------------------------------- docker queries
# Single running container of a compose service in the INFRA project, or die.
infra_cid() {
  local svc=$1 ids n
  ids=$(docker ps -q --filter "label=com.docker.compose.project=${INFRA_PROJECT}" \
                     --filter "label=com.docker.compose.service=${svc}")
  n=$(printf '%s\n' "$ids" | grep -c . || true)
  [[ "$n" == "1" ]] || die "expected exactly 1 running '${svc}' container in compose project '${INFRA_PROJECT}', found ${n}"
  printf '%s' "$ids"
}

cinfo() { docker inspect -f "$1" "$2"; }   # cinfo '<go template>' <container>

# Source path / volume name of the mount at a destination inside a container.
mount_source() { cinfo "{{range .Mounts}}{{if eq .Destination \"$2\"}}{{if .Name}}{{.Name}}{{else}}{{.Source}}{{end}}{{end}}{{end}}" "$1"; }
mount_type()   { cinfo "{{range .Mounts}}{{if eq .Destination \"$2\"}}{{.Type}}{{end}}{{end}}" "$1"; }

container_state() { # running-healthy | running | exited | missing | unhealthy | starting
  local out
  out=$(docker inspect -f '{{if .State.Running}}{{if .State.Health}}{{.State.Health.Status}}{{else}}running{{end}}{{else}}exited{{end}}' "$1" 2>/dev/null) || { echo missing; return 0; }
  echo "$out"
}

container_exists() { docker inspect "$1" >/dev/null 2>&1; }

# wait_healthy <container> <seconds>: succeed when the container reports healthy.
wait_healthy() {
  local name=$1 limit=$2 t=0 s
  while (( t < limit )); do
    s=$(container_state "$name")
    case "$s" in
      healthy) return 0 ;;
      exited|missing|unhealthy) return 1 ;;
    esac
    sleep 3; t=$((t + 3))
  done
  return 1
}

# Containers (running or not) of a compose project, optionally filtered by service.
project_containers() { # <project> [service]
  local f=(--filter "label=com.docker.compose.project=$1")
  [[ -n "${2:-}" ]] && f+=(--filter "label=com.docker.compose.service=$2")
  docker ps -aq "${f[@]}"
}

# Stop (gracefully, in parallel) and remove containers; never touches volumes (no -v).
stop_rm() { # <grace-seconds> <container...>
  local grace=$1 c; shift
  [[ $# -gt 0 ]] || return 0
  for c in "$@"; do
    (
      t0=$SECONDS; name="$(docker inspect -f '{{.Name}}' "$c" 2>/dev/null || echo "$c")"
      docker stop -t "$grace" "$c" >/dev/null 2>&1 || true
      log "  stopped ${name#/} in $((SECONDS - t0))s"
    ) &
  done
  wait
  docker rm "$@" >/dev/null 2>&1 || true
}

# Atomic write: stdin -> <path> (same directory temp file + rename).
atomic_write() {
  local path=$1 tmp
  tmp="$(dirname "$path")/.$(basename "$path").$$"
  cat >"$tmp" && mv -f "$tmp" "$path"
}
