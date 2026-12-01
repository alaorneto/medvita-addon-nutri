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


ASSESSMENT_SEQUENCE = "med_nutrition.assessment"


def register_assessments() -> None:
    """The assessment (sealed when finalized) and its measures, compositions and growth indicators."""
    from skeleton.events.registry import EventType, register_event_type
    from skeleton.sequences.registry import SequenceSpec, register_sequence
    from skeleton.system.registry import SealPolicy, TableSpec, register

    from .models import AnthropometricMeasure, Assessment, BodyCompositionResult, GrowthAssessment

    register(
        TableSpec(
            model=Assessment,
            description=_("Avaliações nutricionais: rascunho do autor até a finalização, que sela a avaliação."),
            label=_("Avaliações nutricionais"),
            scope="organization",
            read_fields=(
                *CLINICAL_REFERENCES,
                "code",
                "assessed_at",
                "author",
                "encounter",
                "supersedes",
                "sex",
                "age_days",
                "age_months",
                "status",
                "bmi",
                "bmi_class",
                "bmi_zscore",
                "bmi_formula_version",
                "note",
                "seal_digest",
            ),
            write_fields=(),
            sensitive_fields=("sex", "age_days", "age_months", "bmi", "bmi_class", "bmi_zscore", "note"),
            expose_api=False,
            access_parent="workspace",
            seal=SealPolicy(attachments="frozen", comments="frozen"),
        )
    )
    for model, fields, sensitive, description, label in (
        (
            AnthropometricMeasure,
            ("assessment", "measure", "value"),
            ("measure", "value"),
            _("Medidas de cada avaliação."),
            _("Medidas antropométricas"),
        ),
        (
            BodyCompositionResult,
            (
                "assessment",
                "protocol_code",
                "protocol_version",
                "fat_formula",
                "fat_formula_version",
                "inputs",
                "body_density",
                "fat_percent",
                "fat_mass_kg",
                "lean_mass_kg",
                "checked",
                "source",
            ),
            ("inputs", "body_density", "fat_percent", "fat_mass_kg", "lean_mass_kg"),
            _("Composição corporal de cada avaliação, com o protocolo e a versão."),
            _("Composição corporal"),
        ),
        (
            GrowthAssessment,
            (
                "assessment",
                "indicator",
                "reference",
                "formula_version",
                "value",
                "zscore",
                "percentile",
                "classification",
            ),
            ("value", "zscore", "percentile", "classification"),
            _("Indicadores de crescimento da OMS de cada avaliação."),
            _("Indicadores de crescimento"),
        ),
    ):
        register(
            TableSpec(
                model=model,
                description=description,
                label=label,
                scope="organization",
                read_fields=fields,
                write_fields=(),
                sensitive_fields=sensitive,
                expose_api=False,
                access_parent="assessment",
            )
        )
    register_sequence(
        SequenceSpec(key=ASSESSMENT_SEQUENCE, period="none", template="A{number:08d}", owner_app=APP_LABEL)
    )
    register_event_type(
        EventType(
            code="med_nutrition.assessment_finalized",
            table_key="med_nutrition.assessment",
            payload_fields=("code", "chart", "patient", "status"),
            owner_app=APP_LABEL,
        )
    )


def register_energy_and_pregnancy() -> None:
    """The energy expenditure of an assessment and the follow-up of a pregnancy (#26, #27)."""
    from skeleton.system.registry import TableSpec, register

    from .models import EnergyAssessment, PregnancyFollowUp

    register(
        TableSpec(
            model=EnergyAssessment,
            description=_("Gasto energético de cada avaliação: fórmula da TMB e versão, e as quatro parcelas."),
            label=_("Gastos energéticos"),
            scope="organization",
            read_fields=(
                "assessment",
                "bmr_formula",
                "bmr_formula_version",
                "bmr_kcal",
                "activity_factor",
                "activities",
                "activities_kcal",
                "clinical_adjustments",
                "adjustments_kcal",
                "tee_kcal",
                "target_kcal",
                "target_macros",
                "checked",
            ),
            write_fields=(),
            sensitive_fields=(
                "bmr_kcal",
                "activity_factor",
                "activities",
                "activities_kcal",
                "clinical_adjustments",
                "adjustments_kcal",
                "tee_kcal",
                "target_kcal",
                "target_macros",
            ),
            expose_api=False,
            access_parent="assessment",
        )
    )
    register(
        TableSpec(
            model=PregnancyFollowUp,
            description=_("Acompanhamento da gestação no prontuário: datação, IMC pré-gestacional e gemelaridade."),
            label=_("Acompanhamentos de gestação"),
            scope="organization",
            read_fields=(
                *CLINICAL_REFERENCES,
                "lmp_date",
                "ultrasound_date",
                "ultrasound_weeks",
                "pre_pregnancy_weight_kg",
                "height_cm",
                "pre_pregnancy_bmi",
                "twins",
                "status",
                "ended_on",
                "started_by",
            ),
            write_fields=(),
            sensitive_fields=(
                "lmp_date",
                "ultrasound_date",
                "ultrasound_weeks",
                "pre_pregnancy_weight_kg",
                "height_cm",
                "pre_pregnancy_bmi",
                "twins",
                "status",
                "ended_on",
            ),
            expose_api=False,
            access_parent="workspace",
        )
    )


SURVEY_SEQUENCE = "med_nutrition.survey"


def register_surveys() -> None:
    """The dietary survey (sealed when finalized) and its photographed items (#29)."""
    from skeleton.sequences.registry import SequenceSpec, register_sequence
    from skeleton.system.registry import SealPolicy, TableSpec, register

    from .models import DietarySurvey, DietarySurveyItem

    register(
        TableSpec(
            model=DietarySurvey,
            description=_("Inquéritos alimentares: recordatório de 24 h, dia habitual e frequência alimentar."),
            label=_("Inquéritos alimentares"),
            scope="organization",
            read_fields=(
                *CLINICAL_REFERENCES,
                "code",
                "kind",
                "surveyed_at",
                "reference_date",
                "author",
                "encounter",
                "sex",
                "age_months",
                "life_stage",
                "status",
                "totals",
                "incomplete",
                "note",
                "seal_digest",
            ),
            write_fields=(),
            sensitive_fields=(
                "kind",
                "reference_date",
                "sex",
                "age_months",
                "life_stage",
                "totals",
                "incomplete",
                "note",
            ),
            expose_api=False,
            access_parent="workspace",
            seal=SealPolicy(attachments="frozen", comments="frozen"),
        )
    )
    register(
        TableSpec(
            model=DietarySurveyItem,
            description=_("Alimentos de cada inquérito, fotografados com a versão da tabela e os nutrientes."),
            label=_("Itens dos inquéritos alimentares"),
            scope="organization",
            read_fields=(
                "survey",
                "position",
                "meal",
                "food_ref",
                "food_name",
                "source_code",
                "source_version",
                "nutrients_per_100g",
                "measure_key",
                "measure_label",
                "measure_grams",
                "quantity",
                "grams",
                "times",
                "period",
            ),
            write_fields=(),
            sensitive_fields=(
                "meal",
                "food_ref",
                "food_name",
                "nutrients_per_100g",
                "measure_label",
                "measure_grams",
                "quantity",
                "grams",
                "times",
                "period",
            ),
            expose_api=False,
            access_parent="survey",
        )
    )
    register_sequence(SequenceSpec(key=SURVEY_SEQUENCE, period="none", template="I{number:08d}", owner_app=APP_LABEL))
