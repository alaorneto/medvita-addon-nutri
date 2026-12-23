"""Tables, sections, contributions and registries of the clinical nutrition app, registered in ``ready()``."""

from __future__ import annotations

from typing import Any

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

    from .models import (
        NutritionistScopeSelection,
        NutritionProfile,
        NutritionWorkspace,
        ReferenceValidation,
        ScopeCatalogItem,
        ScopeCustomItem,
    )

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
                "target_weight_kg",
                "last_entry_at",
            ),
            write_fields=(),
            sensitive_fields=(
                "dietary_pattern",
                "restrictions",
                "intolerances",
                "preferences",
                "goal",
                "target_weight_kg",
            ),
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
    register(
        TableSpec(
            model=ScopeCustomItem,
            description=_("Itens que a organização acrescentou à lista do que o nutricionista pode usar."),
            label=_("Itens próprios da lista do nutricionista"),
            scope="organization",
            read_fields=(
                "workspace",
                "kind",
                "code",
                "label",
                "group",
                "reference",
                "category",
                "unit",
                "daily_min",
                "daily_max",
                "author",
                "author_council_label",
                "is_active",
            ),
            write_fields=(),
            sensitive_fields=(),
            personal_fields=("author_council_label",),
            expose_api=False,
            access_parent="workspace",
        )
    )
    register(
        TableSpec(
            model=ReferenceValidation,
            description=_(
                "Quem da organização validou cada versão de fórmula, dado de referência e tabela de alimentos."
            ),
            label=_("Validações da organização"),
            scope="organization",
            read_fields=(
                "workspace",
                "kind",
                "code",
                "version",
                "fingerprint",
                "validated_by",
                "validated_by_name",
                "validated_by_council_label",
                "validated_at",
                "note",
                "revoked_at",
                "revoked_by",
            ),
            write_fields=(),
            sensitive_fields=(),
            personal_fields=("validated_by_name", "validated_by_council_label"),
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


PLAN_SEQUENCE = "med_nutrition.plan"
MEAL_PLAN_DOCUMENT = "med_nutrition.meal_plan"
_PHOTO_FIELDS = (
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
)
_PHOTO_SENSITIVE = (
    "food_ref",
    "food_name",
    "nutrients_per_100g",
    "measure_label",
    "measure_grams",
    "quantity",
    "grams",
)


def register_plans() -> None:
    """The meal plan (sealed when finalized), its meals, items and substitutes, and the templates (#33 to #38)."""
    from applications.med_records.service_api import DocumentKind, register_document_kind
    from skeleton.events.registry import EventType, register_event_type
    from skeleton.sequences.registry import SequenceSpec, register_sequence
    from skeleton.system.registry import SealPolicy, TableSpec, register

    from .models import Meal, MealItem, MealItemSubstitute, MealPlan, PlanTemplate

    register(
        TableSpec(
            model=PlanTemplate,
            description=_("Modelos de plano alimentar da clínica ou pessoais, sem dado de paciente."),
            label=_("Modelos de plano alimentar"),
            scope="organization",
            read_fields=(
                "workspace",
                "name",
                "tags",
                "author",
                "kind",
                "content",
                "food_source_code",
                "food_source_version",
                "is_active",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="workspace",
        )
    )
    register(
        TableSpec(
            model=MealPlan,
            description=_("Planos alimentares: rascunho do autor até a finalização, que sela o plano."),
            label=_("Planos alimentares"),
            scope="organization",
            read_fields=(
                *CLINICAL_REFERENCES,
                "code",
                "title",
                "kind",
                "food_source_code",
                "food_source_version",
                "target_kcal",
                "target_macros",
                "energy_assessment",
                "starts_on",
                "ends_on",
                "author",
                "status",
                "supersedes",
                "template",
                "internal_note",
                "patient_guidance",
                "origin",
                "approved_by",
                "sex",
                "age_months",
                "life_stage",
                "acknowledged_alerts",
                "document",
                "delivered_at",
                "delivered_via",
                "delivery_content",
                "seal_digest",
            ),
            write_fields=(),
            sensitive_fields=(
                "title",
                "target_kcal",
                "target_macros",
                "internal_note",
                "patient_guidance",
                "sex",
                "age_months",
                "life_stage",
                "acknowledged_alerts",
                "delivery_content",
            ),
            expose_api=False,
            access_parent="workspace",
            seal=SealPolicy(attachments="frozen", comments="frozen"),
        )
    )
    register(
        TableSpec(
            model=Meal,
            description=_("Refeições de cada plano alimentar."),
            label=_("Refeições"),
            scope="organization",
            read_fields=("plan", "label", "time", "position", "free_text"),
            write_fields=(),
            sensitive_fields=("label", "time", "free_text"),
            expose_api=False,
            access_parent="plan",
        )
    )
    register(
        TableSpec(
            model=MealItem,
            description=_("Alimentos de cada refeição, fotografados com a tabela, a versão e os nutrientes."),
            label=_("Itens das refeições"),
            scope="organization",
            read_fields=("meal", "plan", "position", *_PHOTO_FIELDS, "group_code", "note", "source_mismatch"),
            write_fields=(),
            sensitive_fields=(*_PHOTO_SENSITIVE, "note"),
            expose_api=False,
            access_parent="meal",
        )
    )
    register(
        TableSpec(
            model=MealItemSubstitute,
            description=_("Substitutos de cada item, por grupo ou por equivalência calórica."),
            label=_("Substituições"),
            scope="organization",
            read_fields=("item", "plan", *_PHOTO_FIELDS, "basis"),
            write_fields=(),
            sensitive_fields=_PHOTO_SENSITIVE,
            expose_api=False,
            # The core allows at most 3 hops and the item is already the third (workspace, plan, meal, item).
            access_parent="plan",
        )
    )
    register_sequence(SequenceSpec(key=PLAN_SEQUENCE, period="none", template="P{number:08d}", owner_app=APP_LABEL))
    register_event_type(
        EventType(
            code="med_nutrition.plan_finalized",
            table_key="med_nutrition.mealplan",
            payload_fields=("code", "chart", "patient", "status"),
            owner_app=APP_LABEL,
        )
    )
    register_document_kind(
        DocumentKind(
            code=MEAL_PLAN_DOCUMENT,
            label=_("Plano alimentar"),
            notice=_("Emitido pela nutrição clínica a partir de um plano finalizado; as tabelas ficam no plano."),
        )
    )


PRESCRIPTION_SEQUENCE = "med_nutrition.prescription"
PRESCRIPTION_DOCUMENT = "med_nutrition.supplement_prescription"
LAB_SCOPE = "med_nutrition.council"


def register_prescriptions() -> None:
    """The supplement catalog, the prescription (sealed when issued), its items and the templates (#40, #41), and
    the rule of the Core's lab orders (#42)."""
    from applications.med_records.service_api import DocumentKind, register_document_kind, register_lab_scope
    from skeleton.events.registry import EventType, register_event_type
    from skeleton.sequences.registry import SequenceSpec, register_sequence
    from skeleton.system.registry import SealPolicy, TableSpec, register

    from .council import lab_scope
    from .models import PrescriptionItem, PrescriptionTemplate, SupplementPrescription, SupplementProduct

    register(
        TableSpec(
            model=SupplementProduct,
            description=_("Produtos e fórmulas manipuladas da clínica, com a categoria e os ingredientes."),
            label=_("Produtos e fórmulas"),
            scope="organization",
            read_fields=(
                "workspace",
                "name",
                "kind",
                "category",
                "ingredients",
                "unit_label",
                "default_route",
                "is_active",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="workspace",
        )
    )
    register(
        TableSpec(
            model=PrescriptionTemplate,
            description=_("Modelos de prescrição por protocolo, da clínica ou pessoais, sem dado de paciente."),
            label=_("Modelos de prescrição"),
            scope="organization",
            read_fields=("workspace", "name", "protocol", "items", "author", "is_active"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="workspace",
        )
    )
    register(
        TableSpec(
            model=SupplementPrescription,
            description=_("Prescrições de suplementos e fórmulas: rascunho do autor até a emissão, que sela."),
            label=_("Prescrições de suplementos"),
            scope="organization",
            read_fields=(
                *CLINICAL_REFERENCES,
                "code",
                "author",
                "encounter",
                "issued_at",
                "status",
                "document",
                "protocol",
                "supersedes",
                "patient_guidance",
                "age_months",
                "council",
                "council_label",
                "scope_token",
                "acknowledged_alerts",
                "seal_digest",
            ),
            write_fields=(),
            sensitive_fields=("patient_guidance", "age_months", "acknowledged_alerts"),
            personal_fields=("council_label",),
            expose_api=False,
            access_parent="workspace",
            seal=SealPolicy(attachments="frozen", comments="frozen"),
        )
    )
    register(
        TableSpec(
            model=PrescriptionItem,
            description=_("Itens de cada prescrição: produto ou fórmula, dose e posologia."),
            label=_("Itens das prescrições"),
            scope="organization",
            read_fields=(
                "prescription",
                "position",
                "category",
                "kind",
                "product_ref",
                "display_name",
                "formula",
                "quantity",
                "unit_label",
                "times_per_day",
                "duration_days",
                "route",
                "instructions",
            ),
            write_fields=(),
            sensitive_fields=(
                "category",
                "product_ref",
                "display_name",
                "formula",
                "quantity",
                "unit_label",
                "times_per_day",
                "duration_days",
                "route",
                "instructions",
            ),
            expose_api=False,
            access_parent="prescription",
        )
    )
    register_sequence(
        SequenceSpec(key=PRESCRIPTION_SEQUENCE, period="none", template="S{number:08d}", owner_app=APP_LABEL)
    )
    register_event_type(
        EventType(
            code="med_nutrition.prescription_issued",
            table_key="med_nutrition.supplementprescription",
            payload_fields=("code", "chart", "patient", "status", "document"),
            owner_app=APP_LABEL,
        )
    )
    register_document_kind(
        DocumentKind(
            code=PRESCRIPTION_DOCUMENT,
            label=_("Prescrição de suplementos"),
            notice=_("Emitida pela nutrição clínica; o que cada profissional prescreve segue o conselho dele."),
        )
    )
    register_lab_scope(LAB_SCOPE, lab_scope)


def register_photos() -> None:
    """The photographs of evolution by pose: only the reference of the chart's attachment (#93)."""
    from skeleton.system.registry import TableSpec, register

    from .models import EvolutionPhoto

    register(
        TableSpec(
            model=EvolutionPhoto,
            description=_("Fotos de evolução por pose: a referência do anexo do prontuário, a pose e a data."),
            label=_("Fotos de evolução"),
            scope="organization",
            read_fields=(
                *CLINICAL_REFERENCES,
                "attachment_id",
                "pose",
                "taken_on",
                "assessment",
                "note",
                "author",
                "is_active",
            ),
            write_fields=(),
            sensitive_fields=("attachment_id", "pose", "taken_on", "assessment", "note"),
            expose_api=False,
            access_parent="workspace",
        )
    )


def register_periodization() -> None:
    """The training periodization and its phases, with the professional's targets (#95)."""
    from skeleton.system.registry import TableSpec, register

    from .models import TrainingPeriodization, TrainingPhase

    register(
        TableSpec(
            model=TrainingPeriodization,
            description=_("Periodização do treino do paciente, com as fases e as metas do profissional."),
            label=_("Periodizações de treino"),
            scope="organization",
            read_fields=(*CLINICAL_REFERENCES, "title", "notes", "author", "is_active"),
            write_fields=(),
            sensitive_fields=("title", "notes"),
            expose_api=False,
            access_parent="workspace",
        )
    )
    register(
        TableSpec(
            model=TrainingPhase,
            description=_("Fases da periodização: datas e metas de energia e de macronutrientes por quilo."),
            label=_("Fases de treino"),
            scope="organization",
            read_fields=(
                "periodization",
                "label",
                "kind",
                "starts_on",
                "ends_on",
                "target_kcal",
                "protein_g_per_kg",
                "carbohydrate_g_per_kg",
                "lipid_g_per_kg",
                "notes",
            ),
            write_fields=(),
            sensitive_fields=(
                "label",
                "starts_on",
                "ends_on",
                "target_kcal",
                "protein_g_per_kg",
                "carbohydrate_g_per_kg",
                "lipid_g_per_kg",
                "notes",
            ),
            expose_api=False,
            access_parent="periodization",
        )
    )


def _reads_workspace(*, actor: Any) -> bool:
    from django.core.exceptions import PermissionDenied

    from skeleton.service_api import ServiceError

    from . import policies

    try:
        policies.require_workspace(actor)
    except (ServiceError, PermissionDenied):
        return False
    return True


def register_library_tabs() -> None:
    """Plan templates and products, in the same row of tabs of the foods and the recipes (#105)."""
    from applications.med_foods.service_api import LibraryTab, register_library_tab

    register_library_tab(
        LibraryTab(
            "med_nutrition.templates",
            _("Modelos de plano"),
            "med_nutrition:templates",
            10,
            "copy",
            _reads_workspace,
        )
    )
    register_library_tab(
        LibraryTab(
            "med_nutrition.products", _("Produtos e fórmulas"), "med_nutrition:products", 40, "cube", _reads_workspace
        )
    )
