"""Translate the server-message / email catalogues (backend/locale) with Claude."""

from django.core.management.base import BaseCommand, CommandError

from localization.languages import TARGET_LANGUAGES
from localization.po import compile_catalogs, translate_catalogs
from localization.translator import TranslationUnavailable


class Command(BaseCommand):
    help = (
        "Fill empty or fuzzy entries of backend/locale/{ru,uk}/LC_MESSAGES/django.po with "
        "Claude, then compile the .mo files. Entries corrected by hand are kept.\n\n"
        "Refresh the English strings first (needs GNU gettext, e.g. in a throwaway "
        "container: apk add gettext):\n"
        "  python manage.py makemessages -l ru -l uk --no-obsolete --ignore=admin.py "
        "--ignore='templates/admin/*' --ignore='static/*' --ignore='media/*' --ignore='db/*'"
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="List what would be translated.")
        parser.add_argument(
            "--force", action="store_true", help="Retranslate every entry, hand edits included."
        )
        parser.add_argument("--language", choices=TARGET_LANGUAGES, help="Only this language.")
        parser.add_argument(
            "--compile-only", action="store_true", help="Only rebuild the .mo files."
        )

    def handle(self, *args, **opts):
        if opts["compile_only"]:
            for path in compile_catalogs():
                self.stdout.write(f"compiled {path}")
            return
        languages = (opts["language"],) if opts["language"] else TARGET_LANGUAGES
        try:
            report = translate_catalogs(
                languages=languages, force=opts["force"], dry_run=opts["dry_run"]
            )
        except (TranslationUnavailable, FileNotFoundError) as exc:
            raise CommandError(str(exc)) from exc
        if opts["dry_run"]:
            for line in report.planned:
                self.stdout.write(f"  {line}")
            self.stdout.write(self.style.NOTICE(f"{len(report.planned)} entr(ies) would be translated."))
            return
        self.stdout.write(self.style.SUCCESS(f"Translated {report.translated} entr(ies)."))
        for line in report.failed:
            self.stdout.write(self.style.WARNING(f"  not translated (kept English): {line}"))
