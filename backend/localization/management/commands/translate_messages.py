"""Translate the storefront's interface texts (frontend-marketplace/messages) with Claude."""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from localization.frontend_messages import default_messages_dir, translate_messages
from localization.languages import TARGET_LANGUAGES
from localization.translator import TranslationUnavailable


class Command(BaseCommand):
    help = (
        "Bring frontend-marketplace/messages/ru.json and uk.json up to date with en.json: "
        "new and changed English texts are translated, hand corrections are kept. Commit "
        "the three catalogues together with translation-state.json.\n\n"
        "--check translates nothing and needs no API key: it fails when a text is missing, "
        "outdated or obsolete (for CI)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--messages-dir",
            type=Path,
            help=f"Folder with en.json (default: {default_messages_dir()}).",
        )
        parser.add_argument("--language", choices=TARGET_LANGUAGES, help="Only this language.")
        parser.add_argument("--dry-run", action="store_true", help="List what would be translated.")
        parser.add_argument(
            "--check",
            action="store_true",
            help="Fail if anything needs translating or reviewing; changes nothing.",
        )
        parser.add_argument(
            "--force", action="store_true", help="Translate every text again (hand corrections kept)."
        )
        parser.add_argument(
            "--include-manual",
            action="store_true",
            help="Also replace hand corrections whose English has changed since "
            "(with --force: every hand correction).",
        )

    def handle(self, *args, **opts):
        languages = (opts["language"],) if opts["language"] else TARGET_LANGUAGES
        report_only = opts["dry_run"] or opts["check"]
        try:
            report = translate_messages(
                opts["messages_dir"],
                languages=languages,
                force=opts["force"],
                include_manual=opts["include_manual"],
                dry_run=report_only,
            )
        except (TranslationUnavailable, FileNotFoundError, ValueError) as exc:
            raise CommandError(str(exc)) from exc

        if opts["check"]:
            for line in report.problems:
                self.stdout.write(f"  {line}")
            if report.problems:
                raise CommandError(
                    f"{len(report.problems)} interface text problem(s). Run "
                    "`python manage.py translate_messages` and commit the result."
                )
            self.stdout.write(self.style.SUCCESS("Interface translations are up to date."))
            return

        if opts["dry_run"]:
            for line in report.planned:
                self.stdout.write(f"  {line}")
            self.stdout.write(self.style.NOTICE(f"{len(report.planned)} text(s) would be translated."))
        else:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Translated {report.translated} text(s); copied {report.kept_english} "
                    "kept in English."
                )
            )
            for line in report.failed:
                self.stdout.write(self.style.WARNING(f"  not translated (English shown): {line}"))
        for line in report.manual_outdated:
            self.stdout.write(
                self.style.WARNING(f"  hand correction kept, but its English changed: {line}")
            )
        for line in report.obsolete:
            self.stdout.write(f"  removed (no longer in en.json): {line}" if not report_only else f"  obsolete: {line}")
        for key in report.unknown_notes:
            self.stdout.write(self.style.WARNING(f"  translator-notes.json names no message: {key}"))
