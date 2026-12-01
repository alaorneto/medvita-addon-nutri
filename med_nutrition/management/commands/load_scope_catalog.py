"""Load a version of the package's list of what a nutritionist may use (by default ``refdata/scope_catalog_v1.csv``).

    python -m django load_scope_catalog --version v1            # validates the package file
    python -m django load_scope_catalog --version v1 --confirm  # writes it

The list only offers options: the organization's selection frees them (plan, section 22.5). Like
the other load commands: validated first, an error names the line, nothing written without
``--confirm``, a loaded version never changes, and a new version becomes the current one.
"""

from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from skeleton.tenancy.context import command_context

DEFAULT_FILE = Path(__file__).resolve().parents[2] / "refdata" / "scope_catalog_v1.csv"


class Command(BaseCommand):
    help = "Load a version of the list of what a nutritionist may use (the package's file by default)."

    def create_parser(self, prog_name, subcommand, **kwargs):
        kwargs.setdefault("conflict_handler", "resolve")
        return super().create_parser(prog_name, subcommand, **kwargs)

    def add_arguments(self, parser):
        parser.add_argument("path", type=Path, nargs="?", default=DEFAULT_FILE)
        parser.add_argument("--version", dest="catalog_version", required=True, help="The list version (v1).")
        parser.add_argument("--confirm", action="store_true", help="Write the list (without it, only validate).")

    def handle(self, *args, path: Path, catalog_version: str, confirm: bool, **options):
        from ...catalog import CatalogError, check_version, read_scope_catalog
        from ...models import ScopeCatalogItem

        if not path.is_file():
            raise CommandError("File not found.")
        try:
            version = check_version(catalog_version)
            text = path.read_text(encoding="utf-8-sig")
            rows = read_scope_catalog(text.splitlines())
        except UnicodeDecodeError:
            raise CommandError("Use a UTF-8 file.") from None
        except CatalogError as error:
            raise CommandError(str(error)) from None
        with command_context(reason="med_nutrition:load_scope_catalog"), transaction.atomic():
            stored = {
                (row.kind, row.code, row.label, row.group, row.reference)
                for row in ScopeCatalogItem.all_objects.filter(catalog_version=version)
            }
            if stored:
                if stored != {(row.kind, row.code, row.label, row.group, row.reference) for row in rows}:
                    raise CommandError(f"Version {version} is already loaded with another content; load a new version.")
                self.stdout.write(f"Version {version} is already loaded; nothing changed.")
                return
            if not confirm:
                self.stdout.write(f"{len(rows)} items are valid; nothing was written (use --confirm).")
                return
            for old in ScopeCatalogItem.objects.filter(is_current=True).select_for_update():
                old.is_current = False
                old.save(update_fields={"is_current"})
            for row in rows:
                ScopeCatalogItem(
                    kind=row.kind,
                    code=row.code,
                    label=row.label,
                    group=row.group,
                    reference=row.reference,
                    catalog_version=version,
                    is_current=True,
                ).save()
        self.stdout.write(f"Version {version} loaded: {len(rows)} items; it is the current one.")
