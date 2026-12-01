"""Load a version of the substitution groups (by default the package's ``refdata/food_groups_v1.csv``).

    python -m django load_food_groups --version v1            # validates the package file
    python -m django load_food_groups --version v1 --confirm  # writes it

Like the other load commands: validated first, nothing written without ``--confirm``, a loaded
version never changes, and a new version becomes the current one.
"""

from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from skeleton.tenancy.context import command_context

DEFAULT_FILE = Path(__file__).resolve().parents[2] / "refdata" / "food_groups_v1.csv"


class Command(BaseCommand):
    help = "Load a version of the substitution groups from a CSV file (the package's by default)."

    def create_parser(self, prog_name, subcommand, **kwargs):
        kwargs.setdefault("conflict_handler", "resolve")
        return super().create_parser(prog_name, subcommand, **kwargs)

    def add_arguments(self, parser):
        parser.add_argument("path", type=Path, nargs="?", default=DEFAULT_FILE)
        parser.add_argument("--version", dest="catalog_version", required=True, help="The catalog version (v1).")
        parser.add_argument("--confirm", action="store_true", help="Write the groups (without it, only validate).")

    def handle(self, *args, path: Path, catalog_version: str, confirm: bool, **options):
        from ...catalog import CatalogError, check_version, read_file, read_groups
        from ...models import FoodGroup

        if not path.is_file():
            raise CommandError("File not found.")
        try:
            version = check_version(catalog_version)
            rows = read_groups(read_file(path))
        except CatalogError as error:
            raise CommandError(str(error)) from None
        with command_context(reason="med_foods:load_food_groups"), transaction.atomic():
            stored = {
                (row.code, row.name, row.exchange_basis_kcal.normalize())
                for row in FoodGroup.all_objects.filter(catalog_version=version)
            }
            if stored:
                if stored != {(row.code, row.name, row.exchange_basis_kcal.normalize()) for row in rows}:
                    raise CommandError(f"Version {version} is already loaded with another content; load a new version.")
                self.stdout.write(f"Version {version} is already loaded; nothing changed.")
                return
            if not confirm:
                self.stdout.write(f"{len(rows)} groups are valid; nothing was written (use --confirm).")
                return
            for old in FoodGroup.objects.filter(is_current=True).select_for_update():
                old.is_current = False
                old.save(update_fields={"is_current"})
            for row in rows:
                FoodGroup(
                    code=row.code,
                    name=row.name,
                    exchange_basis_kcal=row.exchange_basis_kcal,
                    catalog_version=version,
                    is_current=True,
                ).save()
        self.stdout.write(f"Version {version} loaded: {len(rows)} groups; it is the current one.")
