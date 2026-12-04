"""CI: new migrations must not break the version that is still serving during a blue/green release.

Runs inside the backend image (no database needed). Every migration that is NOT listed in
.github/ci/migration-baseline.txt (the migrations that existed when this check was introduced) is checked with the
same rules as the deploy-time guard (deploy/guard_migrations.py):

  * a NOT NULL column without db_default on an existing table  -> FAILS here. Easy fix, so fix it now:
    `models.BooleanField(default=False)` -> `models.BooleanField(default=False, db_default=False)`
    (`CharField(blank=True, default="")` -> add `db_default=""`), then run makemigrations again.
  * removing / renaming a column, table or model                -> reported only. That is sometimes the point;
    the deploy refuses it unless the release is started with allow_breaking_migrations (docs/CICD_RUNBOOK.md §3).
"""

import os
import sys

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.settings")
sys.path.insert(0, os.getcwd())
sys.path.insert(1, "/guard")

import django  # noqa: E402

django.setup()

from django.db.migrations import operations as ops  # noqa: E402
from django.db.migrations.loader import MigrationLoader  # noqa: E402

import guard_migrations as guard  # noqa: E402

baseline = set()
with open("/ci/migration-baseline.txt") as f:
    for line in f:
        line = line.strip()
        if line and not line.startswith("#"):
            baseline.add(line)

loader = MigrationLoader(None, ignore_no_migrations=True)
project_apps = {d for d in os.listdir(".") if os.path.isdir(os.path.join(d, "migrations"))}
new = sorted(
    key for key in loader.graph.nodes if key[0] in project_apps and f"{key[0]}.{key[1]}" not in baseline
)
print(f"migrations not in the baseline: {len(new)}")

# Migrations the base of this change already has (written by run-backend-tests.sh; empty = unknown). Those were
# judged by the CI run that introduced them and may already be applied in production: they are not audited again
# (a later verdict could not be acted on - an applied migration is not rewritten). What is audited is the migrations
# of THIS change. A table they create is new: the serving version never writes to it, so a NOT NULL column on it
# cannot break its INSERTs (the deploy guard applies the same rule to the server's pending plan). Without a base,
# every migration since the baseline is audited and only the same migration's CreateModel counts as new.
shipped = set()
if os.path.exists("/ci/shipped-migrations.txt"):
    with open("/ci/shipped-migrations.txt") as f:
        shipped = {line.strip() for line in f if line.strip()}
if shipped:
    new = [key for key in new if f"{key[0]}.{key[1]}" not in shipped]
    print(f"migrations of this change (not in the base): {len(new)}")
created_in_change = set()
if shipped:
    created_in_change = {
        (app, op.name_lower)
        for app, name in new
        for op in loader.graph.nodes[(app, name)].operations
        if isinstance(op, ops.CreateModel)
    }

errors, notes = [], []
for app, name in new:
    migration = loader.graph.nodes[(app, name)]
    state_before = loader.project_state((app, name), at_end=False)
    created = set(created_in_change)
    for op in migration.operations:
        if isinstance(op, ops.CreateModel):
            created.add((app, op.name_lower))
        nn = guard.not_null_reason(op, app, state_before, created)
        if nn:
            errors.append(f"{app}.{name}: {nn}")
        br = guard.breaking_reason(op)
        if br:
            notes.append(f"{app}.{name}: {br}")

for n in notes:
    print(f"::warning title=Breaking migration (deploy needs allow_breaking_migrations)::{n}")
for e in errors:
    print(f"::error title=Migration breaks the running version during a release::{e}")
if errors:
    print("Fix: keep the default in the database - add db_default=<same value> to the field (or null=True), "
          "then makemigrations again. See docs/CICD_RUNBOOK.md section 3.")
    sys.exit(1)
print("new migrations are safe for a zero-downtime release")
