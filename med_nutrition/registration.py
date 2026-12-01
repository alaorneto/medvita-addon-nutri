"""Tables, sections, contributions and registries of the clinical nutrition app, registered in ``ready()``."""

from __future__ import annotations

from django.utils.translation import gettext_lazy as _

APP_LABEL = "med_nutrition"
WORKSPACE_TABLE = "med_nutrition.nutritionworkspace"
CLINICAL_REFERENCES = ("workspace", "chart", "archive", "patient")


def _workspace_update(record, *, user, values):
    """Generic gateway update of the workspace: only its name."""
    for name, value in values.items():
        setattr(record, name, value)
    record.save(update_fields=set(values))


def register_tables() -> None:
    from skeleton.system.record_operations import RecordOperations, register_record_operations
    from skeleton.system.registry import TableSpec, register

    from .models import NutritionistScopeSelection, NutritionProfile, NutritionWorkspace, ScopeCatalogItem

    register(
        TableSpec(
            model=NutritionWorkspace,
            description=_("A nutrição clínica da clínica: quem a lê usa o módulo; os pacientes vêm dos prontuários."),
            label=_("Nutrição clínica"),
            scope="organization",
            read_fields=("name", "is_default", "owner", "visibility"),
            write_fields=("name",),
            sensitive_fields=(),
            expose_api=True,
        )
    )
    register_record_operations(WORKSPACE_TABLE, RecordOperations(update=_workspace_update))
    register(
        TableSpec(
            model=NutritionProfile,
            description=_("Perfil nutricional do paciente no prontuário: padrão alimentar, restrições e objetivo."),
            label=_("Perfis nutricionais"),
            scope="organization",
            read_fields=(
                *CLINICAL_REFERENCES,
                "dietary_pattern",
                "restrictions",
                "intolerances",
                "preferences",
                "goal",
                "last_entry_at",
            ),
            write_fields=(),
            sensitive_fields=("dietary_pattern", "restrictions", "intolerances", "preferences", "goal"),
            expose_api=False,
            access_parent="workspace",
        )
    )
    register(
        TableSpec(
            model=ScopeCatalogItem,
            description=_(
                "Lista do pacote do que o nutricionista pode usar, global, carregada com load_scope_catalog."
            ),
            label=_("Lista do que o nutricionista pode usar"),
            scope="global",
            read_fields=("kind", "code", "label", "group", "reference", "catalog_version", "is_current"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
        )
    )
    register(
        TableSpec(
            model=NutritionistScopeSelection,
            description=_("O que a organização liberou ao nutricionista e quem decidiu."),
            label=_("Seleção do que o nutricionista pode usar"),
            scope="organization",
            read_fields=(
                "workspace",
                "kind",
                "item_code",
                "enabled",
                "decided_by",
                "decided_by_council_label",
                "decided_at",
                "note",
            ),
            write_fields=(),
            sensitive_fields=(),
            personal_fields=("decided_by_council_label",),
            expose_api=False,
            access_parent="workspace",
        )
    )
