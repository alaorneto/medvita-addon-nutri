"""Tables and contributions of the food app, registered in ``ready()``."""

from __future__ import annotations

from django.utils.translation import gettext_lazy as _

APP_LABEL = "med_foods"
LIBRARY_TABLE = "med_foods.foodlibrary"


def _library_update(record, *, user, values):
    """Generic gateway update of the library: only its name."""
    for name, value in values.items():
        setattr(record, name, value)
    record.save(update_fields=set(values))


def register_tables() -> None:
    from skeleton.system.record_operations import RecordOperations, register_record_operations
    from skeleton.system.registry import TableSpec, register

    from .models import (
        CustomFood,
        CustomMeasure,
        Food,
        FoodGroup,
        FoodLibrary,
        FoodSource,
        HouseholdMeasure,
        Recipe,
        RecipeItem,
    )

    register(
        TableSpec(
            model=FoodSource,
            description=_("Versões carregadas das tabelas de composição (TACO, POF), globais, só por load_food_table."),
            label=_("Tabelas de composição"),
            scope="global",
            read_fields=("code", "version", "name", "citation", "license_note", "loaded_at", "is_current"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
        )
    )
    register(
        TableSpec(
            model=Food,
            description=_("Alimentos das tabelas de composição, com os nutrientes por 100 g."),
            label=_("Alimentos (referência)"),
            scope="global",
            read_fields=("source", "source_code", "name", "group_code", "nutrients", "edible_fraction"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
        )
    )
    register(
        TableSpec(
            model=HouseholdMeasure,
            description=_("Medidas caseiras dos alimentos de referência, carregadas com a tabela."),
            label=_("Medidas caseiras (referência)"),
            scope="global",
            read_fields=("food", "label", "grams"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
        )
    )
    register(
        TableSpec(
            model=FoodGroup,
            description=_("Grupos de substituição do catálogo do pacote, carregados com load_food_groups."),
            label=_("Grupos de substituição"),
            scope="global",
            read_fields=("code", "name", "exchange_basis_kcal", "catalog_version", "is_current"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
        )
    )
    register(
        TableSpec(
            model=FoodLibrary,
            description=_("Biblioteca de alimentos da clínica: quem lê a biblioteca lê os alimentos próprios."),
            label=_("Bibliotecas de alimentos"),
            scope="organization",
            read_fields=("name", "is_default", "owner", "visibility"),
            write_fields=("name",),
            sensitive_fields=(),
            expose_api=True,
        )
    )
    register_record_operations(LIBRARY_TABLE, RecordOperations(update=_library_update))
    register(
        TableSpec(
            model=CustomFood,
            description=_("Alimentos próprios e rótulos de industrializados da clínica, por 100 g."),
            label=_("Alimentos próprios"),
            scope="organization",
            read_fields=(
                "library",
                "name",
                "brand",
                "group_code",
                "serving_grams",
                "serving_label",
                "nutrients",
                "label_source",
                "is_active",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="library",
        )
    )
    register(
        TableSpec(
            model=CustomMeasure,
            description=_("Medidas caseiras da clínica para alimentos de referência ou próprios."),
            label=_("Medidas caseiras próprias"),
            scope="organization",
            read_fields=("library", "food_ref", "label", "grams"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="library",
        )
    )

    register(
        TableSpec(
            model=Recipe,
            description=_("Receitas da clínica, com rendimento, porções e os nutrientes por 100 g."),
            label=_("Receitas"),
            scope="organization",
            read_fields=(
                "library",
                "name",
                "servings",
                "yield_grams",
                "instructions",
                "group_code",
                "nutrients",
                "serving_grams",
                "is_active",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="library",
        )
    )
    register(
        TableSpec(
            model=RecipeItem,
            description=_("Ingredientes das receitas, com a fotografia do alimento."),
            label=_("Ingredientes de receitas"),
            scope="organization",
            read_fields=("recipe", "food_ref", "food_name", "nutrients", "grams", "position"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="recipe",
        )
    )


def register_contributions() -> None:
    """The step of the clinic setup list of the Medvita Core (the library set up and a table loaded) and the
    library's own tabs in the row of the nutrition area."""
    from applications.med_patients.service_api import SetupStep, register_setup_step
    from skeleton.web.vocabulary import register_status

    from .service_api import LibraryTab, register_library_tab

    register_status("med_foods.food", {"active": (_("Ativo"), "success"), "inactive": (_("Desativado"), "neutral")})
    register_status("med_foods.recipe", {"active": (_("Ativa"), "success"), "inactive": (_("Desativada"), "neutral")})
    register_setup_step(
        SetupStep("med_foods.setup", _("Tabela de alimentos"), "med_foods:settings", _setup_done, order=60)
    )
    register_library_tab(LibraryTab("med_foods.foods", _("Alimentos"), "med_foods:food_search", 20, "search"))
    register_library_tab(LibraryTab("med_foods.recipes", _("Receitas"), "med_foods:recipes", 30, "book-open"))


def _setup_done(*, actor) -> bool:
    from .service_api import FoodService

    service = FoodService()
    return service.is_set_up(actor=actor) and service.has_current_table(actor=actor)
