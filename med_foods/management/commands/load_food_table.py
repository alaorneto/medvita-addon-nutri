"""Load a version of a composition table (TACO or POF) from the canonical CSV file.

    python -m django load_food_table taco taco.csv --version taco-4ed            # validates
    python -m django load_food_table taco taco.csv --version taco-4ed --confirm  # writes
    python -m django load_food_table taco --packaged --confirm                     # the packaged table

``--packaged`` reads the official table shipped in ``refdata/`` (TACO 4th edition, POF 2008-2009),
with its version, after its SHA-256 matches ``refdata/SHA256SUMS``.

The whole file is validated before anything is written, in one transaction, and an error names
the line. Without ``--confirm`` it only validates. A version already loaded changes nothing (with
the same content it says so; with another content it refuses); a new version creates new rows,
becomes the current one of its table and never changes the rows of the old one. The canonical
format is in ``med_foods/catalog.py``; ``tools/convert_taco.py`` and ``tools/convert_pof.py``
produce it from the official spreadsheets.
"""

from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from skeleton.tenancy.context import command_context

# What each table is and how it must be cited (docs/spec.md, "Carga das bases").
SOURCES = {
    "taco": (
        "TACO — Tabela Brasileira de Composição de Alimentos",
        "Núcleo de Estudos e Pesquisas em Alimentação (NEPA). Tabela brasileira de composição de alimentos – TACO."
        " 4. ed. rev. e ampl. Campinas: NEPA/UNICAMP, 2011.",
        "Uso livre com citação da fonte.",
    ),
    "pof": (
        "POF 2008–2009 — Tabelas de Composição Nutricional dos Alimentos Consumidos no Brasil",
        "Instituto Brasileiro de Geografia e Estatística (IBGE). Pesquisa de Orçamentos Familiares 2008-2009:"
        " tabelas de composição nutricional dos alimentos consumidos no Brasil. Rio de Janeiro: IBGE, 2011.",
        "Dado público do IBGE; citar a fonte.",
    ),
}


def _key(source_code, name, group_code, edible_fraction, nutrients) -> tuple:
    fraction = None if edible_fraction is None else edible_fraction.normalize()
    return (source_code, name, group_code, fraction, tuple(sorted(dict(nutrients).items())))


class Command(BaseCommand):
    help = "Load a version of a composition table (taco, pof) from the canonical CSV file."

    def create_parser(self, prog_name, subcommand, **kwargs):
        # ``--version`` is the table version here, in place of Django's "show the version" option.
        kwargs.setdefault("conflict_handler", "resolve")
        return super().create_parser(prog_name, subcommand, **kwargs)

    def add_arguments(self, parser):
        parser.add_argument("source", choices=sorted(SOURCES))
        parser.add_argument("path", type=Path, nargs="?")
        parser.add_argument("--version", dest="table_version", help="The table version (taco-4ed).")
        parser.add_argument("--packaged", action="store_true", help="Load the official table shipped in refdata/.")
        parser.add_argument("--confirm", action="store_true", help="Write the table (without it, only validate).")

    def handle(self, *args, source: str, path, table_version, confirm: bool, packaged: bool = False, **options):
        from ...catalog import CatalogError, check_version, read_file, read_food_table
        from ...compute import fold
        from ...models import Food, FoodSource
        from ...packaged import TABLES, PackagedFileError, checked

        if packaged:
            if path is not None or table_version:
                raise CommandError("--packaged takes neither a file nor --version.")
            try:
                path = checked(TABLES[source][0])
            except PackagedFileError as error:
                raise CommandError(str(error)) from None
            table_version = TABLES[source][1]
        elif path is None or not table_version:
            raise CommandError("Give the file and --version, or --packaged.")
        if not path.is_file():
            raise CommandError("File not found.")
        try:
            version = check_version(table_version)
            rows = read_food_table(read_file(path))
        except CatalogError as error:
            raise CommandError(str(error)) from None
        name, citation, license_note = SOURCES[source]
        # The core accepts writes to a global app table only in a system context without organization.
        with command_context(reason="med_foods:load_food_table"), transaction.atomic():
            existing = FoodSource.all_objects.filter(code=source, version=version).first()
            if existing is not None:
                stored = {
                    _key(row.source_code, row.name, row.group_code, row.edible_fraction, row.nutrients)
                    for row in Food.all_objects.filter(source=existing)
                }
                wanted = {
                    _key(row.source_code, row.name, row.group_code, row.edible_fraction, row.nutrients) for row in rows
                }
                if stored != wanted:
                    raise CommandError(
                        f"Version {version} of {source} is already loaded with another content; load a new version."
                    )
                self.stdout.write(f"Version {version} of {source} is already loaded; nothing changed.")
                return
            if not confirm:
                self.stdout.write(f"{len(rows)} foods are valid; nothing was written (use --confirm).")
                return
            for old in FoodSource.objects.filter(code=source, is_current=True).select_for_update():
                old.is_current = False
                old.save(update_fields={"is_current"})
            table = FoodSource(
                code=source,
                version=version,
                name=name,
                citation=citation,
                license_note=license_note,
                loaded_at=timezone.now(),
                is_current=True,
            )
            table.save()
            for row in rows:
                Food(
                    source=table,
                    source_code=row.source_code,
                    name=row.name,
                    search_text=fold(row.name)[:320],
                    group_code=row.group_code,
                    nutrients=dict(row.nutrients),
                    edible_fraction=row.edible_fraction,
                ).save()
        self.stdout.write(f"Version {version} of {source} loaded: {len(rows)} foods; it is the current one.")
