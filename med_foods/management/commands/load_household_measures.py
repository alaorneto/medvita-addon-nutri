"""Load the household measures of a loaded table version from the canonical CSV file.

    python -m django load_household_measures pof medidas.csv --version pof-2008-2009            # validates
    python -m django load_household_measures pof medidas.csv --version pof-2008-2009 --confirm  # writes
    python -m django load_household_measures pof --packaged --confirm  # the measures shipped in refdata/

Every ``source_code`` must exist in that version of the table. Like ``load_food_table``: the whole
file is validated first, an error names the line, nothing is written without ``--confirm``, and
measures already loaded for the version are never changed (the same content says so; another
content is refused).
"""

from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from skeleton.tenancy.context import command_context


class Command(BaseCommand):
    help = "Load the household measures of a loaded table version from the canonical CSV file."

    def create_parser(self, prog_name, subcommand, **kwargs):
        kwargs.setdefault("conflict_handler", "resolve")
        return super().create_parser(prog_name, subcommand, **kwargs)

    def add_arguments(self, parser):
        parser.add_argument("source", choices=("taco", "pof"))
        parser.add_argument("path", type=Path, nargs="?")
        parser.add_argument("--version", dest="table_version", help="The loaded table version.")
        parser.add_argument("--packaged", action="store_true", help="Load the measures shipped in refdata/.")
        parser.add_argument("--confirm", action="store_true", help="Write the measures (without it, only validate).")

    def handle(self, *args, source: str, path, table_version, confirm: bool, packaged: bool = False, **options):
        from ...catalog import CatalogError, check_version, read_file, read_measures
        from ...models import Food, FoodSource, HouseholdMeasure
        from ...packaged import MEASURES, PackagedFileError, checked

        if packaged:
            if path is not None or table_version:
                raise CommandError("--packaged takes neither a file nor --version.")
            if source not in MEASURES:
                raise CommandError(f"No measures of {source} are packaged.")
            try:
                path = checked(MEASURES[source][0])
            except PackagedFileError as error:
                raise CommandError(str(error)) from None
            table_version = MEASURES[source][1]
        elif path is None or not table_version:
            raise CommandError("Give the file and --version, or --packaged.")
        if not path.is_file():
            raise CommandError("File not found.")
        try:
            version = check_version(table_version)
            rows = read_measures(read_file(path))
        except CatalogError as error:
            raise CommandError(str(error)) from None
        with command_context(reason="med_foods:load_household_measures"), transaction.atomic():
            table = FoodSource.all_objects.filter(code=source, version=version).first()
            if table is None:
                raise CommandError(f"Version {version} of {source} is not loaded.")
            foods = {row.source_code: row for row in Food.all_objects.filter(source=table)}
            for number, row in enumerate(rows, start=2):
                if row.source_code not in foods:
                    raise CommandError(f"line {number}: unknown source_code {row.source_code}")
            stored = {
                (measure.food.source_code, measure.label, measure.grams.normalize())
                for measure in HouseholdMeasure.all_objects.filter(food__source=table).select_related("food")
            }
            if stored:
                if stored != {(row.source_code, row.label, row.grams.normalize()) for row in rows}:
                    raise CommandError(f"The measures of {source} {version} are already loaded with another content.")
                self.stdout.write(f"The measures of {source} {version} are already loaded; nothing changed.")
                return
            if not confirm:
                self.stdout.write(f"{len(rows)} measures are valid; nothing was written (use --confirm).")
                return
            for row in rows:
                HouseholdMeasure(food=foods[row.source_code], label=row.label, grams=row.grams).save()
        self.stdout.write(f"{len(rows)} measures of {source} {version} loaded.")
