#!/usr/bin/env bash
# db-harden.sh - stop PostgreSQL from accepting password guesses from the internet. Runs ON THE SERVER.
#
#   db-harden.sh status    read-only: how Postgres is published, how pg_hba is set up, password length
#   db-harden.sh apply     tighten pg_hba (zero downtime, no restart, verified, rolls itself back on any doubt)
#   db-harden.sh revert    put the original pg_hba catch-all line back
#
# THE PROBLEM. The stock pg_hba.conf of the postgres image ends with
#       host all all all scram-sha-256
# i.e. "anybody, from any address, may try a password". If the container's port is published on 0.0.0.0 (it is, in
# docker-compose.yml) that is every host on the internet.
#
# WHAT apply CHANGES - exactly one line in $PGDATA/pg_hba.conf, replaced by
#       host all all 10.0.0.0/8     <same method>     \  private/Docker networks: the app, Celery, backups,
#       host all all 172.16.0.0/12  <same method>      > and your SSH tunnel (it arrives from the Docker gateway)
#       host all all 192.168.0.0/16 <same method>     /
#       host all all fc00::/7       <same method>
#       host all all 0.0.0.0/0      reject             <- everyone else is refused BEFORE a password is asked
#       host all all ::/0           reject
# Every other line (unix socket, loopback, replication) is untouched, so backups, WAL archiving, healthchecks and
# `docker exec ... psql` behave exactly as before. It is applied with pg_reload_conf(): no restart, no dropped
# connection, no data touched. Nothing here ever stops, restarts or recreates a container, and the only SQL is SELECT.
#
# SAFETY. The new file is checked with pg_hba_file_rules BEFORE it is loaded; after the reload the live application
# must still be able to log in, otherwise the original file is restored and reloaded automatically.
#
# Environment: INFRA_PROJECT (default landars), HARDEN_ALLOW_RANGES (override the private ranges).

set -Eeuo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "$SELF_DIR/lib.sh"

INFRA_PROJECT="${INFRA_PROJECT:-landars}"
ALLOW_RANGES="${HARDEN_ALLOW_RANGES:-10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 fc00::/7}"
BEGIN_MARK="# BEGIN landars-hardening (managed by deploy/db-harden.sh; do not edit)"
END_MARK="# END landars-hardening"
HBA='$PGDATA/pg_hba.conf'

PG_CID=""

pg_sql() { # SELECT-only helper; the password never leaves the container
  docker exec "$PG_CID" sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -X -qtA -h localhost -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -c "$1"' _ "$1"
}
hba_read()  { docker exec -u postgres "$PG_CID" sh -c "cat $HBA"; }
hba_write() { docker exec -i -u postgres "$PG_CID" sh -c "cat > $HBA.landars-new && chmod 600 $HBA.landars-new && mv -f $HBA.landars-new $HBA"; }

find_pg() {
  need_cmd docker
  docker info >/dev/null 2>&1 || die "cannot talk to Docker"
  PG_CID="$(infra_cid postgres)"
  [[ "$(container_state "$PG_CID")" == healthy ]] || die "postgres container is not healthy - not touching anything"
}

# A running web backend container (managed slot or the old single-compose one) to test a REAL application login.
app_container() {
  local c
  c="$(docker ps -q --filter 'label=landars.role=web' --filter 'name=landars-backend-' | head -1)"
  [[ -n "$c" ]] || c="$(docker ps -q --filter "label=com.docker.compose.project=$INFRA_PROJECT" --filter 'label=com.docker.compose.service=backend' | head -1)"
  printf '%s' "$c"
}

# Exit 0 only if the application can log in to Postgres over TCP the way it does in production.
app_can_login() {
  local c; c="$(app_container)"
  [[ -n "$c" ]] || { warn "no running backend container found to test an application login"; return 2; }
  docker exec "$c" python -c "
import os, sys, psycopg2
try:
    psycopg2.connect(host=os.environ.get('POSTGRES_HOST','postgres'), port=os.environ.get('POSTGRES_PORT') or 5432,
                     dbname=os.environ['POSTGRES_DB'], user=os.environ['POSTGRES_USER'],
                     password=os.environ['POSTGRES_PASSWORD'], connect_timeout=8).close()
except Exception as e:
    print('login failed:', type(e).__name__); sys.exit(1)
" >/dev/null 2>&1
}

hba_errors() { pg_sql "select count(*) from pg_hba_file_rules where error is not null"; }

is_hardened() { local cur; cur="$(hba_read)"; [[ "$cur" == *"$BEGIN_MARK"* ]]; }   # no pipe: grep -q + pipefail is racy

# ------------------------------------------------------------------ status
bind_state() {
  local lines; lines="$(docker port "$PG_CID" 5432/tcp 2>/dev/null || true)"
  if [[ -z "$lines" ]]; then echo "not published to the host"
  elif grep -qvE '^(127\.0\.0\.1|\[::1\]):' <<<"$lines"; then echo "PUBLISHED ON ALL INTERFACES"
  else echo "loopback only"; fi
}

cmd_status() {
  find_pg
  local bs pwlen hardened=0 verdict=ok
  bs="$(bind_state)"
  pwlen="$(docker exec "$PG_CID" sh -c 'printf %s "$POSTGRES_PASSWORD" | wc -c' | tr -d ' ')"
  is_hardened && hardened=1
  [[ "$bs" == "PUBLISHED ON ALL INTERFACES" ]] && (( ! hardened )) && verdict="OPEN TO THE INTERNET"
  # CI logs of a public repository are public: there the details of an unsafe state are not spelled out.
  if [[ "${DB_HARDEN_PUBLIC_LOG:-}" == 1 ]]; then
    step "PostgreSQL exposure (read-only)"
    if [[ "$verdict" == "OPEN TO THE INTERNET" ]]; then log "verdict: ATTENTION - run the 'Harden Postgres' workflow with action=apply (docs/CICD_RUNBOOK.md)"
    else log "verdict: ok (details: run deploy/db-harden.sh status on the server)"; fi
    (( pwlen >= 20 )) || warn "database password is short: see docs/CICD_RUNBOOK.md ('Postgres security')"
    [[ "$verdict" != "OPEN TO THE INTERNET" ]]; return
  fi
  step "PostgreSQL exposure (read-only)"
  log "host port binding : $bs"
  if (( hardened )); then log "pg_hba            : HARDENED (internet addresses are rejected before a password is asked)"
  else log "pg_hba            : STOCK (any address may try a password)"; fi
  log "hba file errors   : $(hba_errors)"
  if (( pwlen < 20 )); then warn "POSTGRES_PASSWORD is only $pwlen characters. Prefer 24+ random characters (see docs/CICD_RUNBOOK.md, 'Postgres security')."
  else log "password length   : ${pwlen} characters"; fi
  [[ "$bs" == "PUBLISHED ON ALL INTERFACES" ]] && (( hardened )) && verdict="reachable but guarded by pg_hba (also bind the port to 127.0.0.1)"
  log "verdict           : $verdict"
  [[ "$verdict" != "OPEN TO THE INTERNET" ]]
}

# ------------------------------------------------------------------ apply
build_new_hba() { # stdin: current file -> stdout: hardened file (awk, on the host)
  local method="$1" ranges="$2"
  awk -v method="$method" -v ranges="$ranges" -v bm="$BEGIN_MARK" -v em="$END_MARK" '
    function emit(   n, r, i) {
      print bm
      print "# original line: " $0
      n = split(ranges, r, " ")
      for (i = 1; i <= n; i++) printf "host    all             all             %-23s %s\n", r[i], method
      print "host    all             all             0.0.0.0/0               reject"
      print "host    all             all             ::/0                    reject"
      print em
    }
    /^[[:space:]]*host[[:space:]]+all[[:space:]]+all[[:space:]]+(all|0\.0\.0\.0\/0)[[:space:]]+[A-Za-z0-9-]+[[:space:]]*$/ && !done { emit(); done = 1; next }
    { print }
    END { if (!done) exit 3 }
  '
}

cmd_apply() {
  find_pg
  if is_hardened; then
    # The FILE is hardened - but a run killed between writing it and pg_reload_conf() would leave Postgres on the
    # old rules in memory. Reloading is harmless, so always do it and verify again.
    log "pg_hba.conf already carries the hardening block: (re)loading it and verifying"
    [[ "$(hba_errors)" == 0 ]] || die "pg_hba.conf has invalid lines - not reloading it; restore pg_hba.conf.pre-hardening.* by hand"
    verify_rule_order || die "the hardening block in pg_hba.conf is not in effect as expected - check the file by hand"
    pg_sql "select pg_reload_conf()" >/dev/null; sleep 2
    app_can_login || die "after reloading, the application could not be confirmed to log in - check the site NOW (revert: action=revert)"
    ok "hardened rules are loaded and the application logs in"
    cmd_status || true
    return 0
  fi
  local cur method ts
  cur="$(hba_read)"
  grep -qE '^[[:space:]]*host[[:space:]]+all[[:space:]]+all[[:space:]]+(all|0\.0\.0\.0/0)[[:space:]]' <<<"$cur" \
    || die "pg_hba.conf has no 'host all all all <method>' line to replace (it was customised). Refusing to guess: nothing changed."
  method="$(awk '/^[[:space:]]*host[[:space:]]+all[[:space:]]+all[[:space:]]+(all|0\.0\.0\.0\/0)[[:space:]]/{print $NF; exit}' <<<"$cur")"
  case "$method" in scram-sha-256|md5) ;; *) warn "catch-all method was '$method'; using scram-sha-256 for the private networks"; method=scram-sha-256 ;; esac
  ts="$(date -u +%Y%m%dT%H%M%SZ)"

  step "Backing up pg_hba.conf"
  docker exec -u postgres "$PG_CID" sh -c "cp -p $HBA $HBA.pre-hardening.$ts"
  ok "saved as pg_hba.conf.pre-hardening.$ts (inside the data volume, next to the original)"

  step "Writing and checking the new rules (not loaded yet)"
  local new
  new="$(build_new_hba "$method" "$ALLOW_RANGES" <<<"$cur")" || die "could not build the new file"
  printf '%s\n' "$new" | hba_write
  local errs; errs="$(hba_errors)"
  if [[ "$errs" != 0 ]]; then
    warn "the new pg_hba has $errs invalid line(s) - restoring"
    docker exec -u postgres "$PG_CID" sh -c "cp -p $HBA.pre-hardening.$ts $HBA"
    die "aborted; nothing was loaded"
  fi
  ok "all rules are syntactically valid"

  step "Loading it (pg_reload_conf: no restart, no dropped connections)"
  pg_sql "select pg_reload_conf()" >/dev/null
  sleep 2

  local login=0
  app_can_login || login=$?
  if (( login == 0 )) && [[ "$(hba_errors)" == 0 ]] && verify_rule_order; then
    ok "the application still logs in; internet addresses are now rejected before any password is requested"
  else
    warn "verification failed (login exit=$login) - restoring the original pg_hba.conf"
    docker exec -u postgres "$PG_CID" sh -c "cp -p $HBA.pre-hardening.$ts $HBA"
    pg_sql "select pg_reload_conf()" >/dev/null; sleep 2
    if app_can_login; then die "rolled back: the original rules are active again and the application can log in"
    else die "ROLLED BACK but the application could not be confirmed - check the site NOW"; fi
  fi
  cmd_status || true
}

# The reject rules must come after every allow and nothing before them may accept an arbitrary address.
verify_rule_order() {
  local rules; rules="$(pg_sql "select type||'|'||array_to_string(database,',')||'|'||coalesce(address,'')||'|'||auth_method from pg_hba_file_rules where error is null order by line_number")"
  awk -F'|' '
    $1=="host" && $2=="all" && ($3=="all" || $3=="0.0.0.0" || $3=="::") && $4!="reject" { bad=1 }
    $1=="host" && $2=="all" && $4=="reject" { rej++ }
    END { exit (bad || rej < 2) ? 1 : 0 }
  ' <<<"$rules"
}

# ------------------------------------------------------------------ revert
cmd_revert() {
  find_pg
  is_hardened || { ok "not hardened - nothing to revert"; return 0; }
  local cur orig ts
  cur="$(hba_read)"
  orig="$(sed -n 's/^# original line: //p' <<<"$cur" | head -1)"
  [[ -n "$orig" ]] || die "cannot find the original line inside the managed block; restore pg_hba.conf.pre-hardening.* by hand"
  ts="$(date -u +%Y%m%dT%H%M%SZ)"
  docker exec -u postgres "$PG_CID" sh -c "cp -p $HBA $HBA.pre-revert.$ts"
  awk -v bm="$BEGIN_MARK" -v em="$END_MARK" -v orig="$orig" '
    $0 == bm { skipping = 1; print orig; next }
    skipping && $0 == em { skipping = 0; next }
    !skipping { print }
  ' <<<"$cur" | hba_write
  [[ "$(hba_errors)" == 0 ]] || { docker exec -u postgres "$PG_CID" sh -c "cp -p $HBA.pre-revert.$ts $HBA"; die "reverted file invalid; restored"; }
  pg_sql "select pg_reload_conf()" >/dev/null; sleep 2
  app_can_login && ok "original pg_hba restored; the application logs in" || warn "COULD NOT CONFIRM the application login after revert"
}

case "${1:-}" in
  status) cmd_status ;;
  apply)  cmd_apply ;;
  revert) cmd_revert ;;
  *) sed -n '2,6p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
