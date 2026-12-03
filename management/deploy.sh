#!/bin/bash
#
# RETIRED. Do not run deployments with this script any more.
#
# It ran `docker compose down` + `up` over the WHOLE stack (postgres and redis included), `makemigrations` on
# the server, and `docker volume prune`. That is the sequence that recreates containers and puts data at risk,
# and it cannot coexist with the blue/green layout (it would stop the database and a stray `up` would start a
# second copy of the app).
#
# Releases are now done by GitHub Actions (.github/workflows/deploy.yml) calling deploy/deploy.sh on the server:
# zero downtime, the database is never restarted or recreated. See docs/CICD_RUNBOOK.md.
#
#   - normal release:      push to main
#   - redeploy / roll back: GitHub -> Actions -> Deploy -> Run workflow -> sha = the commit you want
#
# The previous contents of this file are in git history (before the commit that introduced deploy/).
echo "management/deploy.sh is retired. Use the 'Deploy' GitHub Actions workflow (see docs/CICD_RUNBOOK.md)." >&2
exit 1
