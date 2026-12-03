"""Pre-deploy migration guard. Runs INSIDE the new backend image, read-only (it never applies anything).

During a blue/green release the OLD version keeps serving traffic against the SAME database while the new
version's migrations are applied. Adding tables/columns/indexes is safe. Removing or renaming something the
old code still reads is not: the old version would start failing the moment the migration lands.

This script asks Django which migrations are still unapplied (exactly the set `migrate` is about to run) and
reports any that contain a schema-breaking operation.

A new NOT NULL column counts as breaking too: Django adds it with a temporary default and then DROPS that default
in the database, so every INSERT the old version still makes into that table (it does not know the column) fails
until traffic is switched. The zero-downtime way is `db_default=...` (the default stays in the database) or
`null=True`; then this guard is silent.

Exit codes: 0 = nothing breaking (or nothing pending), 3 = breaking migration(s) pending, 1 = could not check.
Output is plain text, one fact per line, safe to print in a public CI log (names only, no data).
"""

import os
import re
import sys

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.settings")
# `python /tmp/guard_migrations.py` puts /tmp (the script's folder) on sys.path, not the project root.
sys.path.insert(0, os.getcwd())

import django  # noqa: E402

django.setup()

from django.db import connection  # noqa: E402
from django.db.migrations import operations as ops  # noqa: E402
from django.db.migrations.executor import MigrationExecutor  # noqa: E402
from django.db.models import NOT_PROVIDED  # noqa: E402

# Operations that make the previous release's code fail against the migrated schema.
BREAKING_OPS = (
    ops.RemoveField,
    ops.DeleteModel,
    ops.RenameField,
    ops.RenameModel,
    ops.AlterModelTable,
)
# Raw SQL that drops/renames/truncates.
BREAKING_SQL = re.compile(r"\b(DROP|RENAME|TRUNCATE)\b", re.IGNORECASE)


def sql_text(op):
    sql = getattr(op, "sql", "")
    if isinstance(sql, (list, tuple)):
        parts = []
        for item in sql:
            parts.append(item[0] if isinstance(item, (list, tuple)) else str(item))
        return " ".join(parts)
    return str(sql)


def needs_value_on_insert(field):
    """True if an INSERT that omits this column fails (NOT NULL and no default kept in the database)."""
    if getattr(field, "many_to_many", False) or field.null:
        return False
    return getattr(field, "db_default", NOT_PROVIDED) is NOT_PROVIDED


def not_null_reason(op, app_label, state_before, new_models):
    """New/now NOT NULL columns on tables the running version already writes to."""
    if isinstance(op, ops.AddField):
        if (app_label, op.model_name_lower) in new_models:
            return None  # the table is created by this same release: the old code never writes to it
        if needs_value_on_insert(op.field):
            return f"AddField {op.model_name}.{op.name} is NOT NULL without db_default (use db_default=... or null=True)"
    if isinstance(op, ops.AlterField) and needs_value_on_insert(op.field):
        model = state_before.models.get((app_label, op.model_name_lower))
        old = model.fields.get(op.name) if model else None
        if old is not None and old.null:
            return f"AlterField {op.model_name}.{op.name} becomes NOT NULL without db_default"
    return None


def breaking_reason(op):
    if isinstance(op, BREAKING_OPS):
        return type(op).__name__
    if isinstance(op, ops.RunSQL) and BREAKING_SQL.search(sql_text(op)):
        return "RunSQL(" + BREAKING_SQL.search(sql_text(op)).group(1).upper() + ")"
    if isinstance(op, ops.SeparateDatabaseAndState):
        for inner in op.database_operations:
            reason = breaking_reason(inner)
            if reason:
                return "SeparateDatabaseAndState/" + reason
    return None


def main():
    executor = MigrationExecutor(connection)
    targets = executor.loader.graph.leaf_nodes()
    plan = executor.migration_plan(targets)

    print(f"pending_migrations={len(plan)}")
    breaking = []
    new_models = set()  # tables created by this release (CreateModel earlier in the plan)
    for migration, backwards in plan:
        label = f"{migration.app_label}.{migration.name}"
        print(f"pending {label}")
        if backwards:
            breaking.append((label, "backwards migration"))
            continue
        state_before = executor.loader.project_state((migration.app_label, migration.name), at_end=False)
        for op in migration.operations:
            if isinstance(op, ops.CreateModel):
                new_models.add((migration.app_label, op.name_lower))
            reason = breaking_reason(op) or not_null_reason(op, migration.app_label, state_before, new_models)
            if reason:
                breaking.append((label, reason))

    for label, reason in breaking:
        print(f"BREAKING {label}: {reason}")
    print(f"breaking_migrations={len(breaking)}")
    return 3 if breaking else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - any failure to check must stop the deploy
        print(f"guard_error={type(exc).__name__}: {exc}")
        sys.exit(1)
