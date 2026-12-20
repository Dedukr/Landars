"""Translate catalogue content (products, cards, shelves, sections, holidays) with Claude."""

from django.core.management.base import BaseCommand, CommandError

from localization.registry import REGISTRY
from localization.services import sweep
from localization.translator import TranslationUnavailable, Translator


class Command(BaseCommand):
    help = (
        "Translate every missing or outdated Russian / Ukrainian catalogue field. "
        "Translations edited by hand in the admin are never touched. Normally this runs "
        "by itself (on every save and every 30 minutes); use it for the first fill or "
        "after a bulk import."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="List what would be translated.")
        parser.add_argument(
            "--force",
            action="store_true",
            help="Also redo machine translations that are up to date (hand edits stay).",
        )
        parser.add_argument(
            "--model",
            action="append",
            dest="models",
            choices=sorted({e.label.split(".")[1].lower() for e in REGISTRY}),
            help="Only this model (repeatable), e.g. --model product --model productfamily.",
        )
        parser.add_argument("--limit", type=int, help="At most this many rows per model (a trial run).")
        parser.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"])

    def handle(self, *args, **opts):
        translator = None if opts["dry_run"] else Translator(effort=opts["effort"])
        try:
            report = sweep(
                force=opts["force"],
                dry_run=opts["dry_run"],
                models=opts["models"],
                translator=translator,
                limit=opts["limit"],
            )
        except TranslationUnavailable as exc:
            raise CommandError(str(exc)) from exc
        if opts["dry_run"]:
            for line in report.planned:
                self.stdout.write(f"  {line}")
            self.stdout.write(self.style.NOTICE(f"{len(report.planned)} field(s) would be translated."))
            return
        self.stdout.write(
            self.style.SUCCESS(f"Translated {report.translated} field(s), cleared {report.cleared}.")
        )
        for line in report.failed:
            self.stdout.write(self.style.WARNING(f"  not translated (shows English): {line}"))
        if report.cooling_down:
            self.stdout.write(
                self.style.WARNING(
                    f"Skipped {report.cooling_down} field(s) that failed in the last 24 h. "
                    "To retry them now, edit the English or use the admin's Retranslate "
                    "action on those rows (--force would redo every field)."
                )
            )
