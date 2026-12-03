#!/usr/bin/env bash
# Safety lint for the deploy tooling. CI runs it on every push and PR.
#
# The deploy tooling must never be able to destroy data. This test fails the build if any of the files that
# run on the production server (or drive it from CI) contains a command that can: compose down, volume /
# network removal, prune, `docker rm -v`, SQL that drops/truncates/deletes, stopping or removing the postgres
# or redis containers, or a database statement that is not a plain SELECT.
#
# If you have a genuine reason to add such a command, do it by hand on the server, not through CI.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."

FILES=(deploy/deploy.sh deploy/lib.sh deploy/db-harden.sh deploy/compose/slot.yml deploy/compose/edge.yml
       .github/workflows/deploy.yml .github/workflows/server-preflight.yml .github/workflows/harden-postgres.yml
       .github/actions/ssh-setup/action.yml)
fail=0

# Strip full-line comments so documentation may mention the forbidden words.
body() { sed -E 's/^[[:space:]]*#.*$//' "$1"; }

forbid() { # <description> <ERE>
  local desc=$1 re=$2 f hits
  for f in "${FILES[@]}"; do
    hits="$(body "$f" | grep -nEi -- "$re" || true)"
    if [[ -n "$hits" ]]; then
      echo "FORBIDDEN ($desc) in $f:"; echo "$hits" | sed 's/^/    /'; fail=1
    fi
  done
}

forbid "compose down"                         '(docker[- ]compose|dc_[a-z]+)[^|;&]*[[:space:]]down([[:space:]]|$)'
forbid "legacy docker-compose binary"         '(^|[[:space:];&|(])docker-compose([[:space:]]|$)'
forbid "volume removal/prune"                 'docker[[:space:]]+volume[[:space:]]+(rm|remove|prune)'
forbid "network removal/prune"                'docker[[:space:]]+network[[:space:]]+(rm|remove|prune)'
forbid "prune of anything"                    '(^|[[:space:]])prune([[:space:]]|$)'
forbid "removing volumes together with a container" 'docker[[:space:]]+(container[[:space:]]+)?rm[^|;&]*([[:space:]]-[a-z]*v[a-z]*([[:space:]]|$)|--volumes)'
forbid "--volumes / down -v"                  '(--volumes|[[:space:]]down[[:space:]]+-v)'
forbid "destructive SQL"                      '(^|[^a-z_])(drop|truncate|delete[[:space:]]+from|alter[[:space:]]+table)([^a-z_]|$)'
forbid "stopping/removing postgres or redis"  'docker[[:space:]]+(stop|kill|rm|restart|pause|update)[^|;&]*(PG_CID|REDIS_CID|postgres|redis)'
forbid "compose run against the legacy file" '(^|[[:space:]])-f[[:space:]]+[^[:space:]]*docker-compose\.yml'

# rm -rf is allowed only on the temporary docker-config dir and the CI bundle dirs (.cd.new/.cd.old)
for f in "${FILES[@]}"; do
  hits="$(body "$f" | grep -nE 'rm[[:space:]]+-[a-z]*r' | grep -vE 'PULL_CFG|pull_cfg|\.cd\.(new|old)' || true)"
  if [[ -n "$hits" ]]; then echo "FORBIDDEN (rm -r on an unexpected path) in $f:"; echo "$hits" | sed 's/^/    /'; fail=1; fi
done

# every SQL statement the deploy runs against the database must be a SELECT
hits="$(body deploy/deploy.sh | grep -nE "pg_exec[[:space:]]+['\"]" | grep -viE "pg_exec[[:space:]]+['\"]select " || true)"
if [[ -n "$hits" ]]; then echo "FORBIDDEN (non-SELECT statement via pg_exec) in deploy/deploy.sh:"; echo "$hits" | sed 's/^/    /'; fail=1; fi

# the compose templates must reference, never own, the data: external volumes/network, no db services, no depends_on
for t in deploy/compose/slot.yml deploy/compose/edge.yml; do
  grep -qE '^[[:space:]]+(postgres|redis):' "$t" && { echo "FORBIDDEN: $t defines a postgres/redis service"; fail=1; }
  grep -qE '^[[:space:]]+depends_on:' "$t" && { echo "FORBIDDEN: $t uses depends_on (could start/recreate infrastructure)"; fail=1; }
  python3 - "$t" <<'PY' || fail=1
import sys, re
text = open(sys.argv[1]).read()
for sect in ("volumes", "networks"):
    m = re.search(rf"^{sect}:\n((?:[ ]+.*\n|\n)+)", text, re.M)
    if not m:
        continue
    blocks = re.split(r"\n(?=  [A-Za-z_])", m.group(1).rstrip("\n"))
    for b in blocks:
        if b.strip() and "external: true" not in b:
            print(f"FORBIDDEN: {sys.argv[1]}: {sect} entry is not `external: true`:\n    " + b.strip().replace("\n", "\n    "))
            sys.exit(1)
PY
done

# docker-compose.yml: only nginx may publish a port on a public interface. Databases/redis/backend: loopback only.
python3 - <<'PY' || fail=1
import sys, yaml
d = yaml.safe_load(open("docker-compose.yml"))
bad = []
for name, svc in d["services"].items():
    if name == "nginx":
        continue
    for p in svc.get("ports", []) or []:
        if not str(p).startswith("127.0.0.1:"):
            bad.append(f"{name}: {p}")
if bad:
    print("FORBIDDEN: docker-compose.yml publishes a non-web port on a public interface (bind it to 127.0.0.1):")
    for b in bad:
        print("    " + b)
    sys.exit(1)
PY

if (( fail )); then echo; echo "deploy safety lint FAILED"; exit 1; fi
echo "deploy safety lint passed: no destructive commands in ${#FILES[@]} files"
