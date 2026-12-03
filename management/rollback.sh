#!/bin/bash
#
# RETIRED. Do not use this script.
#
# It stopped the whole stack with `docker compose down`, did `git reset --hard` on the server, and restored the
# database with DROP DATABASE + restore. With the blue/green layout:
#   - to roll the APPLICATION back: GitHub -> Actions -> Deploy -> Run workflow -> sha = the older commit.
#     That is a normal zero-downtime release of already-built images.
#   - to restore the DATABASE (a rare, deliberate act): use management/pg_backup.sh restore (restores into a
#     separate database first and only swaps with --promote), or the pre-release dumps in
#     <project>/.cd-state/backups/*.dump (pg_restore), by hand, with the site in mind. See docs/CICD_RUNBOOK.md.
echo "management/rollback.sh is retired. See docs/CICD_RUNBOOK.md ('Rolling back')." >&2
exit 1
