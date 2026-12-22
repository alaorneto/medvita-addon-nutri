"""Tables of the clinical nutrition app (docs/spec.md, "Modelo de dados").

One container, ``NutritionWorkspace``, says who uses the module; every other table derives from it
(``TableSpec.access_parent``). A clinical row also carries four immutable references (workspace,
chart, archive, patient): the chart's archive says of which patients, and every clinical read and
write needs both (the conjunction of ``policies.py``). The references to other apps are integrity
only: their data is always read through their services. Clinical content is in ``sensitive_fields``.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy

from skeleton.common.models import OrganizationRecord, SealableMixin, SecuredRecord, SystemRecord


class NutritionWorkspace(SecuredRecord):
    """The clinical nutrition of the clinic: who reads it uses the module (patients come from the charts)."""

    name = models.CharField(max_length=120)
    is_default = models.BooleanField(default=False)

    class Meta(SecuredRecord.Meta):
        constraints = SecuredRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("organization",),
                condition=Q(is_default=True, deleted_at__isnull=True),
                name="med_nutrition_one_default_workspace",
                violation_error_code="unique",
            ),
        ]
        ordering = ("-is_default", "name", "sysid")

    def __str__(self) -> str:
        return self.name


class ClinicalRecord(OrganizationRecord):
    """Abstract base of the clinical tables: the workspace and the three references to the chart."""

    workspace = models.ForeignKey(NutritionWorkspace, on_delete=models.PROTECT, related_name="+")
    chart = models.ForeignKey("med_records.PatientChart", on_delete=models.PROTECT, related_name="+")
    archive = models.ForeignKey("med_records.Archive", on_delete=models.PROTECT, related_name="+")
    patient = models.ForeignKey("med_patients.Patient", on_delete=models.PROTECT, related_name="+")
    immutable_fields = ("workspace_id", "chart_id", "archive_id", "patient_id")

    class Meta(OrganizationRecord.Meta):
        abstract = True


class DietaryPattern(models.TextChoices):
    OMNIVORE = "omnivore", gettext_lazy("Onívoro")
    VEGETARIAN = "vegetarian", gettext_lazy("Vegetariano")
    VEGAN = "vegan", gettext_lazy("Vegano")
    OTHER = "other", gettext_lazy("Outro")


class Restriction(models.TextChoices):
    """Dietary restrictions that are not allergies (allergies are in the chart, RF-23)."""

    LACTOSE = "lactose", gettext_lazy("Sem lactose")
    GLUTEN = "gluten", gettext_lazy("Sem glúten")
    FODMAP = "fodmap", gettext_lazy("Baixo FODMAP")
    SUGAR = "sugar", gettext_lazy("Sem açúcar adicionado")
    SODIUM = "sodium", gettext_lazy("Hipossódica")
    RELIGIOUS = "religious", gettext_lazy("Restrição religiosa")


class NutritionProfile(ClinicalRecord):
    """The nutrition profile of a patient in a chart: pattern, restrictions, intolerances, preferences and goal."""

    dietary_pattern = models.CharField(max_length=12, choices=DietaryPattern.choices, default=DietaryPattern.OMNIVORE)
    restrictions = models.JSONField(default=list, blank=True)
    intolerances = models.TextField(blank=True)
    preferences = models.TextField(blank=True)
    goal = models.TextField(blank=True)
    target_weight_kg = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    last_entry_at = models.DateTimeField()

    class Meta(ClinicalRecord.Meta):
        constraints = ClinicalRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("chart",),
                condition=Q(deleted_at__isnull=True),
                name="med_nutrition_one_profile_per_chart",
                violation_error_code="unique",
            ),
        ]
        ordering = ("-last_entry_at", "sysid")


class ScopeKind(models.TextChoices):
    """What the nutritionist may prescribe or order: the kinds of the package's list (plan, section 22.5)."""

    SUPPLEMENT_CATEGORY = "supplement_category", gettext_lazy("Categoria de suplemento")
    INGREDIENT = "ingredient", gettext_lazy("Ingrediente")
    PRODUCT_TYPE = "product_type", gettext_lazy("Tipo de produto")
    PHYTOTHERAPIC = "phytotherapic", gettext_lazy("Fitoterápico")
    LAB_MARKER = "lab_marker", gettext_lazy("Exame (marcador)")
    LAB_PANEL = "lab_panel", gettext_lazy("Exame (painel)")


class ScopeCatalogItem(SystemRecord):
    """An option of the package's list of what a nutritionist may use: global, written only by ``load_scope_catalog``.

    The list frees nothing: only the organization's selection does.
    """

    kind = models.CharField(max_length=20, choices=ScopeKind.choices)
    code = models.CharField(max_length=60)
    label = models.CharField(max_length=200)
    group = models.CharField(max_length=120, blank=True)
    reference = models.CharField(max_length=300, blank=True)
    catalog_version = models.CharField(max_length=20)
    is_current = models.BooleanField(default=True)
    immutable_fields = ("kind", "code", "label", "group", "reference", "catalog_version")

    class Meta(SystemRecord.Meta):
        constraints = SystemRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("catalog_version", "kind", "code"), name="med_nutrition_scope_item_code"),
        ]
        ordering = ("catalog_version", "kind", "group", "label", "code")


class NutritionistScopeSelection(OrganizationRecord):
    """Whether one option of the list is enabled for the nutritionists of the organization, and who decided."""

    workspace = models.ForeignKey(NutritionWorkspace, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=20, choices=ScopeKind.choices)
    item_code = models.CharField(max_length=60)
    enabled = models.BooleanField(default=False)
    decided_by = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    decided_by_council_label = models.CharField(max_length=40)
    decided_at = models.DateTimeField()
    note = models.CharField(max_length=300, blank=True)
    immutable_fields = ("workspace_id", "kind", "item_code")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("workspace", "kind", "item_code"),
                condition=Q(deleted_at__isnull=True),
                name="med_nutrition_one_selection_per_item",
                violation_error_code="unique",
            ),
        ]
        ordering = ("kind", "item_code")


CUSTOM_SCOPE_KINDS = (ScopeKind.SUPPLEMENT_CATEGORY, ScopeKind.INGREDIENT, ScopeKind.PHYTOTHERAPIC)


class ScopeCustomItem(OrganizationRecord):
    """An item the organization added to the list of what the nutritionist may use (#89, decision of 2026-12-15).

    A category of supplement, an ingredient or a phytotherapic, with a code ``org.<slug>`` that never
    collides with the package's. An ingredient or phytotherapic has its category and unit and may have
    a daily range (``daily_min``/``daily_max``, in the unit): a prescription out of it is an alert that
    asks for acknowledgement, like the UL. Like the package's list it frees nothing: the selection does.
    Deactivating keeps the row (nothing is deleted).
    """

    workspace = models.ForeignKey(NutritionWorkspace, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=20, choices=ScopeKind.choices)
    code = models.CharField(max_length=60)
    label = models.CharField(max_length=200)
    group = models.CharField(max_length=120, blank=True)
    reference = models.CharField(max_length=300, blank=True)
    category = models.CharField(max_length=60, blank=True)
    unit = models.CharField(max_length=8, blank=True)
    daily_min = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    daily_max = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    author = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    author_council_label = models.CharField(max_length=40)
    is_active = models.BooleanField(default=True)
    immutable_fields = ("workspace_id", "kind", "code", "unit", "author_id", "author_council_label")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("workspace", "code"),
                condition=Q(deleted_at__isnull=True),
                name="med_nutrition_one_custom_scope_code",
                violation_error_code="unique",
            ),
        ]
        ordering = ("kind", "label", "code")


class ValidationKind(models.TextChoices):
    """What the organization validates: a formula version, a reference file of the package, a loaded table."""

    FORMULA = "formula", gettext_lazy("Fórmula")
    REFDATA = "refdata", gettext_lazy("Dado de referência")
    FOOD_SOURCE = "food_source", gettext_lazy("Tabela de alimentos")


class ReferenceValidation(OrganizationRecord):
    """A professional of the organization confirmed one version of a formula or of a reference data (G1, 2026-12-15).

    The key is the version **and** its fingerprint: a new version, or a file with another SHA-256, is not
    validated. Revoking marks ``revoked_at``; validating again creates another row (nothing is deleted).
    """

    workspace = models.ForeignKey(NutritionWorkspace, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=12, choices=ValidationKind.choices)
    code = models.CharField(max_length=60)
    version = models.CharField(max_length=40)
    fingerprint = models.CharField(max_length=64)
    validated_by = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    validated_by_name = models.CharField(max_length=160)
    validated_by_council_label = models.CharField(max_length=40)
    validated_at = models.DateTimeField()
    note = models.CharField(max_length=300, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        "sk_accounts.User", on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    immutable_fields = (
        "workspace_id",
        "kind",
        "code",
        "version",
        "fingerprint",
        "validated_by_id",
        "validated_by_name",
        "validated_by_council_label",
        "validated_at",
        "note",
    )

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("workspace", "kind", "code", "version", "fingerprint"),
                condition=Q(deleted_at__isnull=True, revoked_at__isnull=True),
                name="med_nutrition_one_live_validation",
                violation_error_code="unique",
            ),
        ]
        ordering = ("kind", "code", "version", "-validated_at")


class Assessment(SealableMixin, ClinicalRecord):
    """A nutrition assessment of a consultation: measures, BMI, body composition and growth. Finalizing seals it
    (RN-12); a correction is a new assessment that ``supersedes`` it."""

    class Status(models.TextChoices):
        DRAFT = "draft", gettext_lazy("Rascunho")
        FINAL = "final", gettext_lazy("Finalizada")

    code = models.CharField(max_length=20)
    assessed_at = models.DateTimeField()
    author = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    encounter = models.ForeignKey(
        "med_records.Encounter", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    supersedes = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    pregnancy = models.ForeignKey(
        "PregnancyFollowUp", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # Photographs of the patient at the assessment: the sex and the age the formulas used.
    sex = models.CharField(max_length=10)
    age_days = models.PositiveIntegerField()
    age_months = models.PositiveIntegerField()
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.DRAFT)
    bmi = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    bmi_class = models.CharField(max_length=20, blank=True)
    bmi_zscore = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    bmi_formula_version = models.PositiveSmallIntegerField(null=True, blank=True)
    note = models.TextField(blank=True)
    seal_fields = (
        "code",
        "assessed_at",
        "sex",
        "age_days",
        "age_months",
        "status",
        "bmi",
        "bmi_class",
        "bmi_zscore",
        "bmi_formula_version",
        "note",
    )
    immutable_fields = (
        *ClinicalRecord.immutable_fields,
        "code",
        "author_id",
        "encounter_id",
        "supersedes_id",
        "pregnancy_id",
    )

    class Meta(ClinicalRecord.Meta):
        constraints = ClinicalRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("organization", "code"), name="med_nutrition_assessment_code"),
        ]
        ordering = ("-assessed_at", "sysid")


class AnthropometricMeasure(OrganizationRecord):
    """One measure of an assessment (codes and valid ranges in ``calc/anthropometry.py``); frozen with its seal."""

    assessment = models.ForeignKey(Assessment, on_delete=models.PROTECT, related_name="+")
    measure = models.CharField(max_length=40)
    value = models.DecimalField(max_digits=8, decimal_places=2)
    seal_parent = "assessment"
    immutable_fields = ("assessment_id", "measure")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("assessment", "measure"),
                condition=Q(deleted_at__isnull=True),
                name="med_nutrition_one_measure_per_code",
                violation_error_code="unique",
            ),
        ]
        ordering = ("measure",)


class BodyCompositionResult(OrganizationRecord):
    """One body composition protocol computed, with the formula code and version (RN-06) and its inputs."""

    class Source(models.TextChoices):
        CALCULATED = "calculated", gettext_lazy("Calculado pelas dobras")
        BIOIMPEDANCE = "bioimpedance", gettext_lazy("Bioimpedância")

    assessment = models.ForeignKey(Assessment, on_delete=models.PROTECT, related_name="+")
    protocol_code = models.CharField(max_length=40)
    protocol_version = models.PositiveSmallIntegerField()
    fat_formula = models.CharField(max_length=20, blank=True)
    fat_formula_version = models.PositiveSmallIntegerField(default=0)
    inputs = models.JSONField(default=dict)
    body_density = models.DecimalField(max_digits=7, decimal_places=5, null=True, blank=True)
    fat_percent = models.DecimalField(max_digits=4, decimal_places=1)
    fat_mass_kg = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    lean_mass_kg = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    checked = models.BooleanField(default=False)
    source = models.CharField(max_length=12, choices=Source.choices, default=Source.CALCULATED)
    seal_parent = "assessment"
    immutable_fields = ("assessment_id",)

    class Meta(OrganizationRecord.Meta):
        ordering = ("protocol_code",)


class GrowthAssessment(OrganizationRecord):
    """One WHO growth indicator of an assessment below 19 years: the z-score, the percentile and the class."""

    assessment = models.ForeignKey(Assessment, on_delete=models.PROTECT, related_name="+")
    indicator = models.CharField(max_length=30)
    reference = models.CharField(max_length=10)
    formula_version = models.PositiveSmallIntegerField()
    value = models.DecimalField(max_digits=8, decimal_places=2)
    zscore = models.DecimalField(max_digits=5, decimal_places=2)
    percentile = models.DecimalField(max_digits=4, decimal_places=1)
    classification = models.CharField(max_length=30)
    seal_parent = "assessment"
    immutable_fields = ("assessment_id",)

    class Meta(OrganizationRecord.Meta):
        ordering = ("indicator",)


class PregnancyFollowUp(ClinicalRecord):
    """The follow-up of a pregnancy in a chart (RF-33, RN-04): dating, pre-pregnancy BMI and twins; one active per chart."""

    class Status(models.TextChoices):
        ACTIVE = "active", gettext_lazy("Em acompanhamento")
        ENDED = "ended", gettext_lazy("Encerrada")

    lmp_date = models.DateField(null=True, blank=True)
    ultrasound_date = models.DateField(null=True, blank=True)
    ultrasound_weeks = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    pre_pregnancy_weight_kg = models.DecimalField(max_digits=5, decimal_places=1)
    height_cm = models.DecimalField(max_digits=5, decimal_places=1)
    pre_pregnancy_bmi = models.DecimalField(max_digits=4, decimal_places=1)
    twins = models.BooleanField(default=False)
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.ACTIVE)
    ended_on = models.DateField(null=True, blank=True)
    started_by = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    immutable_fields = (*ClinicalRecord.immutable_fields, "started_by_id")

    class Meta(ClinicalRecord.Meta):
        constraints = ClinicalRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("chart",),
                condition=Q(status="active", deleted_at__isnull=True),
                name="med_nutrition_one_active_pregnancy",
                violation_error_code="unique",
            ),
            models.CheckConstraint(
                condition=Q(lmp_date__isnull=False) | Q(ultrasound_date__isnull=False, ultrasound_weeks__isnull=False),
                name="med_nutrition_pregnancy_dated",
            ),
        ]
        ordering = ("-created_at", "sysid")


class EnergyAssessment(OrganizationRecord):
    """The energy expenditure of an assessment (RN-02, RN-03): the BMR formula and version and the four parts."""

    assessment = models.ForeignKey(Assessment, on_delete=models.PROTECT, related_name="+")
    bmr_formula = models.CharField(max_length=40)
    bmr_formula_version = models.PositiveSmallIntegerField()
    bmr_kcal = models.PositiveIntegerField()
    activity_factor = models.DecimalField(max_digits=4, decimal_places=3)
    activities = models.JSONField(default=list, blank=True)
    activities_kcal = models.IntegerField()
    clinical_adjustments = models.JSONField(default=list, blank=True)
    adjustments_kcal = models.IntegerField()
    tee_kcal = models.PositiveIntegerField()
    target_kcal = models.PositiveIntegerField(null=True, blank=True)
    target_macros = models.JSONField(default=dict, blank=True)
    checked = models.BooleanField(default=False)
    seal_parent = "assessment"
    immutable_fields = ("assessment_id",)

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("assessment",),
                condition=Q(deleted_at__isnull=True),
                name="med_nutrition_one_energy_per_assessment",
                violation_error_code="unique",
            ),
        ]


class DietarySurvey(SealableMixin, ClinicalRecord):
    """A dietary survey (RF-07): a 24-hour recall, a habitual day or a food frequency questionnaire.

    The items photograph the food's name, source version and nutrients per 100 g, so the totals stay
    the same after a new version of the food table (RN-05). Finalizing seals it with its items.
    """

    class Kind(models.TextChoices):
        RECALL_24H = "recall_24h", gettext_lazy("Recordatório de 24 horas")
        HABITUAL_DAY = "habitual_day", gettext_lazy("Dia alimentar habitual")
        FFQ = "ffq", gettext_lazy("Questionário de frequência alimentar")

    class Status(models.TextChoices):
        DRAFT = "draft", gettext_lazy("Rascunho")
        FINAL = "final", gettext_lazy("Finalizado")

    code = models.CharField(max_length=20)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    surveyed_at = models.DateTimeField()
    reference_date = models.DateField(null=True, blank=True)
    author = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    encounter = models.ForeignKey(
        "med_records.Encounter", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # Photographs of the patient for the DRI: sex, age and life stage ("", "pregnancy", "lactation").
    sex = models.CharField(max_length=10)
    age_months = models.PositiveIntegerField()
    life_stage = models.CharField(max_length=10, blank=True)
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.DRAFT)
    # Daily totals per nutrient, unrounded (decimal strings), and the nutrients some item lacked.
    totals = models.JSONField(default=dict, blank=True)
    incomplete = models.JSONField(default=list, blank=True)
    note = models.TextField(blank=True)
    seal_fields = (
        "code",
        "kind",
        "surveyed_at",
        "reference_date",
        "sex",
        "age_months",
        "life_stage",
        "status",
        "totals",
        "incomplete",
        "note",
    )
    # The kind changes in the draft (it opens as a 24-hour recall) and is frozen by the seal.
    immutable_fields = (*ClinicalRecord.immutable_fields, "code", "author_id", "encounter_id")

    class Meta(ClinicalRecord.Meta):
        constraints = ClinicalRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("organization", "code"), name="med_nutrition_survey_code"),
        ]
        ordering = ("-surveyed_at", "sysid")


class DietarySurveyItem(OrganizationRecord):
    """One food of a survey, photographed: name, source and version, nutrients per 100 g, measure and amount."""

    class Period(models.TextChoices):
        DAY = "day", gettext_lazy("por dia")
        WEEK = "week", gettext_lazy("por semana")
        MONTH = "month", gettext_lazy("por mês")

    survey = models.ForeignKey(DietarySurvey, on_delete=models.PROTECT, related_name="+")
    position = models.PositiveSmallIntegerField()
    meal = models.CharField(max_length=60, blank=True)
    food_ref = models.CharField(max_length=40)
    food_name = models.CharField(max_length=200)
    source_code = models.CharField(max_length=20)
    source_version = models.CharField(max_length=40)
    nutrients_per_100g = models.JSONField(default=dict)
    # The measure chosen: "" (grams), "serving" (the label's serving) or the sysid of a household measure.
    measure_key = models.CharField(max_length=40, blank=True)
    measure_label = models.CharField(max_length=80, blank=True)
    measure_grams = models.DecimalField(max_digits=9, decimal_places=3, null=True, blank=True)
    quantity = models.DecimalField(max_digits=8, decimal_places=3)
    # quantity × measure, exact (never rounded before the totals).
    grams = models.DecimalField(max_digits=16, decimal_places=6)
    times = models.PositiveSmallIntegerField(default=1)
    period = models.CharField(max_length=5, choices=Period.choices, default=Period.DAY)
    seal_parent = "survey"
    immutable_fields = ("survey_id",)

    class Meta(OrganizationRecord.Meta):
        ordering = ("position", "sysid")


class PlanTemplate(OrganizationRecord):
    """A meal plan template of the clinic, or personal when ``author`` is set (RF-20); never patient data.

    ``content`` is ``{"meals": [{"label", "time", "free_text", "items": [{"food_ref", "measure_key",
    "quantity", "note"}]}]}``: the foods are read again (photographed) when a plan is made from it.
    """

    workspace = models.ForeignKey(NutritionWorkspace, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=120)
    tags = models.JSONField(default=list, blank=True)
    author = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    kind = models.CharField(max_length=10, default="calculated")
    content = models.JSONField(default=dict)
    food_source_code = models.CharField(max_length=20, blank=True)
    food_source_version = models.CharField(max_length=40, blank=True)
    is_active = models.BooleanField(default=True)
    immutable_fields = ("workspace_id", "author_id")

    class Meta(OrganizationRecord.Meta):
        ordering = ("name", "sysid")


class MealPlan(SealableMixin, ClinicalRecord):
    """A meal plan (RF-16, RF-17): calculated (meals with photographed items) or free (meals with text).

    The plan keeps the chosen food table (RN-05) and every item the photograph of its nutrients
    (RN-06). Every change uses the plan revision as CAS; finalizing seals it with its meals, items
    and substitutes. ``status``, ``document`` and the delivery stay outside the seal: a final plan may be
    archived, issued as a document of the chart and handed to the patient.
    """

    class Kind(models.TextChoices):
        CALCULATED = "calculated", gettext_lazy("Calculado")
        FREE = "free", gettext_lazy("Livre")

    class Status(models.TextChoices):
        DRAFT = "draft", gettext_lazy("Rascunho")
        FINAL = "final", gettext_lazy("Finalizado")
        PUBLISHED = "published", gettext_lazy("Publicado")
        ARCHIVED = "archived", gettext_lazy("Arquivado")

    class Origin(models.TextChoices):
        MANUAL = "manual", gettext_lazy("Manual")
        TEMPLATE = "template", gettext_lazy("Modelo")
        ASSISTANT = "assistant", gettext_lazy("Assistente")

    class Delivery(models.TextChoices):
        PORTAL = "portal", gettext_lazy("Pelo portal")
        PRINT = "print", gettext_lazy("Impresso")

    code = models.CharField(max_length=20)
    title = models.CharField(max_length=120, blank=True)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.CALCULATED)
    food_source_code = models.CharField(max_length=20, blank=True)
    food_source_version = models.CharField(max_length=40, blank=True)
    target_kcal = models.PositiveIntegerField(null=True, blank=True)
    target_macros = models.JSONField(default=dict, blank=True)
    energy_assessment = models.ForeignKey(
        "EnergyAssessment", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    starts_on = models.DateField(null=True, blank=True)
    ends_on = models.DateField(null=True, blank=True)
    author = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    supersedes = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    template = models.ForeignKey(PlanTemplate, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    internal_note = models.TextField(blank=True)
    patient_guidance = models.TextField(blank=True)
    origin = models.CharField(max_length=10, choices=Origin.choices, default=Origin.MANUAL)
    approved_by = models.ForeignKey(
        "sk_accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # Photographs of the patient for the DRI percentages, as in the survey.
    sex = models.CharField(max_length=10)
    age_months = models.PositiveIntegerField()
    life_stage = models.CharField(max_length=10, blank=True)
    # The serious alerts the author acknowledged when finalizing (RF-23).
    acknowledged_alerts = models.JSONField(default=list, blank=True)
    document = models.ForeignKey(
        "med_records.ClinicalDocument", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # The phase of the training periodization the plan follows (#95), chosen with the draft; out of the seal.
    training_phase = models.ForeignKey(
        "TrainingPhase", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # When and how the author last handed the plan to the patient (#105); out of the seal.
    delivered_at = models.DateTimeField(null=True, blank=True)
    delivered_via = models.CharField(max_length=6, choices=Delivery.choices, blank=True)
    # What the portal's person cannot ask the other apps (``portal.write_content``), written at the delivery.
    delivery_content = models.JSONField(default=dict, blank=True)
    seal_fields = (
        "code",
        "title",
        "kind",
        "food_source_code",
        "food_source_version",
        "target_kcal",
        "target_macros",
        "starts_on",
        "ends_on",
        "internal_note",
        "patient_guidance",
        "origin",
        "sex",
        "age_months",
        "life_stage",
        "acknowledged_alerts",
    )
    immutable_fields = (
        *ClinicalRecord.immutable_fields,
        "code",
        "author_id",
        "supersedes_id",
        "template_id",
        "energy_assessment_id",
        "training_phase_id",
    )

    class Meta(ClinicalRecord.Meta):
        constraints = ClinicalRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("organization", "code"), name="med_nutrition_plan_code"),
        ]
        ordering = ("-created_at", "sysid")


class Meal(OrganizationRecord):
    """A meal of a plan; in a free plan only ``free_text``."""

    plan = models.ForeignKey(MealPlan, on_delete=models.PROTECT, related_name="+")
    label = models.CharField(max_length=60)
    time = models.TimeField(null=True, blank=True)
    position = models.PositiveSmallIntegerField()
    free_text = models.TextField(blank=True)
    seal_parent = "plan"
    immutable_fields = ("plan_id",)

    class Meta(OrganizationRecord.Meta):
        ordering = ("position", "sysid")


class MealItem(OrganizationRecord):
    """A food of a meal, photographed (RN-06). Access derives from the meal (two hops to the container);
    the seal comes from the plan, kept here as an immutable reference."""

    meal = models.ForeignKey(Meal, on_delete=models.PROTECT, related_name="+")
    plan = models.ForeignKey(MealPlan, on_delete=models.PROTECT, related_name="+")
    position = models.PositiveSmallIntegerField()
    food_ref = models.CharField(max_length=40)
    food_name = models.CharField(max_length=200)
    source_code = models.CharField(max_length=20)
    source_version = models.CharField(max_length=40)
    group_code = models.CharField(max_length=40, blank=True)
    nutrients_per_100g = models.JSONField(default=dict)
    measure_key = models.CharField(max_length=40, blank=True)
    measure_label = models.CharField(max_length=80, blank=True)
    measure_grams = models.DecimalField(max_digits=9, decimal_places=3, null=True, blank=True)
    quantity = models.DecimalField(max_digits=8, decimal_places=3)
    grams = models.DecimalField(max_digits=16, decimal_places=6)
    note = models.CharField(max_length=200, blank=True)
    # After a change of the food table, an item without an equivalent in the new table (RN-05).
    source_mismatch = models.BooleanField(default=False)
    seal_parent = "plan"
    immutable_fields = ("meal_id", "plan_id")

    class Meta(OrganizationRecord.Meta):
        ordering = ("position", "sysid")


class MealItemSubstitute(OrganizationRecord):
    """A substitute of an item (RF-18), by food group or by energy. Access derives from the plan: the core allows
    three hops and the item is already the third (workspace, plan, meal, item)."""

    class Basis(models.TextChoices):
        GROUP = "group", gettext_lazy("Mesmo grupo")
        KCAL = "kcal", gettext_lazy("Equivalência calórica")

    item = models.ForeignKey(MealItem, on_delete=models.PROTECT, related_name="+")
    plan = models.ForeignKey(MealPlan, on_delete=models.PROTECT, related_name="+")
    food_ref = models.CharField(max_length=40)
    food_name = models.CharField(max_length=200)
    source_code = models.CharField(max_length=20)
    source_version = models.CharField(max_length=40)
    nutrients_per_100g = models.JSONField(default=dict)
    measure_key = models.CharField(max_length=40, blank=True)
    measure_label = models.CharField(max_length=80, blank=True)
    measure_grams = models.DecimalField(max_digits=9, decimal_places=3, null=True, blank=True)
    quantity = models.DecimalField(max_digits=8, decimal_places=3)
    grams = models.DecimalField(max_digits=16, decimal_places=6)
    basis = models.CharField(max_length=5, choices=Basis.choices)
    seal_parent = "plan"
    immutable_fields = ("item_id", "plan_id")

    class Meta(OrganizationRecord.Meta):
        ordering = ("created_at", "sysid")


class SupplementProduct(OrganizationRecord):
    """A supplement product or compounded formula of the clinic: category, ingredients with the amount per unit."""

    class Kind(models.TextChoices):
        COMMERCIAL = "commercial", gettext_lazy("Produto industrializado")
        COMPOUNDED = "compounded", gettext_lazy("Fórmula manipulada")

    workspace = models.ForeignKey(NutritionWorkspace, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=160)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    category = models.CharField(max_length=40)
    ingredients = models.JSONField(default=list)
    unit_label = models.CharField(max_length=40, default="dose")
    default_route = models.CharField(max_length=40, default="oral")
    is_active = models.BooleanField(default=True)
    immutable_fields = ("workspace_id",)

    class Meta(OrganizationRecord.Meta):
        ordering = ("name", "sysid")


class PrescriptionTemplate(OrganizationRecord):
    """A prescription template by protocol (RF-28): the clinic's, or personal when ``author`` is set."""

    class Protocol(models.TextChoices):
        HYPERTROPHY = "hypertrophy", gettext_lazy("Hipertrofia")
        PREGNANCY = "pregnancy", gettext_lazy("Gestação")
        BARIATRIC = "bariatric", gettext_lazy("Bariátrica")
        OTHER = "other", gettext_lazy("Outro")

    workspace = models.ForeignKey(NutritionWorkspace, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=120)
    protocol = models.CharField(max_length=12, choices=Protocol.choices, default=Protocol.OTHER)
    items = models.JSONField(default=list)
    author = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    is_active = models.BooleanField(default=True)
    immutable_fields = ("workspace_id", "author_id")

    class Meta(OrganizationRecord.Meta):
        ordering = ("protocol", "name", "sysid")


class SupplementPrescription(SealableMixin, ClinicalRecord):
    """A prescription of supplements and formulas (RF-25, RN-07 to RN-09): issued as a document of the chart, with the
    version of the organization's selection photographed; issuing seals it."""

    class Status(models.TextChoices):
        DRAFT = "draft", gettext_lazy("Rascunho")
        ISSUED = "issued", gettext_lazy("Emitida")

    code = models.CharField(max_length=20)
    author = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    encounter = models.ForeignKey(
        "med_records.Encounter", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    issued_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.DRAFT)
    document = models.ForeignKey(
        "med_records.ClinicalDocument", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    protocol = models.ForeignKey(
        PrescriptionTemplate, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    supersedes = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    patient_guidance = models.TextField(blank=True)
    age_months = models.PositiveIntegerField()
    council = models.CharField(max_length=10, blank=True)
    council_label = models.CharField(max_length=80, blank=True)
    scope_token = models.CharField(max_length=64, blank=True)
    acknowledged_alerts = models.JSONField(default=list, blank=True)
    training_phase = models.ForeignKey(
        "TrainingPhase", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    seal_fields = (
        "code",
        "issued_at",
        "status",
        "document_id",
        "patient_guidance",
        "age_months",
        "council",
        "council_label",
        "scope_token",
        "acknowledged_alerts",
    )
    immutable_fields = (
        *ClinicalRecord.immutable_fields,
        "code",
        "author_id",
        "encounter_id",
        "protocol_id",
        "supersedes_id",
        "training_phase_id",
    )

    class Meta(ClinicalRecord.Meta):
        constraints = ClinicalRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("organization", "code"), name="med_nutrition_prescription_code"),
        ]
        ordering = ("-created_at", "sysid")


class PrescriptionItem(OrganizationRecord):
    """An item of a prescription: a product of the catalog (photographed) or a compounded formula, with the posology."""

    prescription = models.ForeignKey(SupplementPrescription, on_delete=models.PROTECT, related_name="+")
    position = models.PositiveSmallIntegerField()
    category = models.CharField(max_length=40)
    kind = models.CharField(max_length=12)
    product_ref = models.CharField(max_length=40, blank=True)
    display_name = models.CharField(max_length=160)
    formula = models.JSONField(default=list)
    quantity = models.DecimalField(max_digits=8, decimal_places=3)
    unit_label = models.CharField(max_length=40)
    times_per_day = models.PositiveSmallIntegerField(default=1)
    duration_days = models.PositiveSmallIntegerField(null=True, blank=True)
    route = models.CharField(max_length=40, default="oral")
    instructions = models.CharField(max_length=500, blank=True)
    seal_parent = "prescription"
    immutable_fields = ("prescription_id",)

    class Meta(OrganizationRecord.Meta):
        ordering = ("position", "sysid")


class EvolutionPhoto(ClinicalRecord):
    """A photograph of the body's evolution by pose (RF-13, #93). The file is an attachment of the chart in the
    Core (``RecordsService.attach_to_chart``): only its reference, the pose and the date are kept here. Removing
    from the comparison marks the row (``is_active``); the attachment stays in the chart."""

    class Pose(models.TextChoices):
        FRONT = "front", gettext_lazy("Frente")
        SIDE = "side", gettext_lazy("Perfil")
        BACK = "back", gettext_lazy("Costas")

    attachment_id = models.UUIDField()
    pose = models.CharField(max_length=5, choices=Pose.choices)
    taken_on = models.DateField()
    assessment = models.ForeignKey("Assessment", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    note = models.CharField(max_length=200, blank=True)
    author = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    is_active = models.BooleanField(default=True)
    immutable_fields = (*ClinicalRecord.immutable_fields, "attachment_id", "author_id")

    class Meta(ClinicalRecord.Meta):
        constraints = ClinicalRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("attachment_id",), name="med_nutrition_photo_attachment"),
        ]
        ordering = ("-taken_on", "pose", "sysid")


class TrainingPeriodization(ClinicalRecord):
    """The training periodization of a patient (RF-34, #95): phases with the professional's targets. No sport
    coefficient comes from the package: every target is typed by the professional."""

    title = models.CharField(max_length=120)
    notes = models.TextField(blank=True)
    author = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    is_active = models.BooleanField(default=True)
    immutable_fields = (*ClinicalRecord.immutable_fields, "author_id")

    class Meta(ClinicalRecord.Meta):
        ordering = ("-created_at", "sysid")


class TrainingPhase(OrganizationRecord):
    """A phase of the periodization: dates and the targets of energy and macronutrients per kilogram."""

    class Kind(models.TextChoices):
        PREPARATION = "preparation", gettext_lazy("Preparação geral")
        SPECIFIC = "specific", gettext_lazy("Preparação específica")
        COMPETITION = "competition", gettext_lazy("Competição")
        TRANSITION = "transition", gettext_lazy("Transição")
        OTHER = "other", gettext_lazy("Outra")

    periodization = models.ForeignKey(TrainingPeriodization, on_delete=models.PROTECT, related_name="+")
    label = models.CharField(max_length=80)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    starts_on = models.DateField()
    ends_on = models.DateField()
    target_kcal = models.PositiveIntegerField(null=True, blank=True)
    protein_g_per_kg = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    carbohydrate_g_per_kg = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    lipid_g_per_kg = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    notes = models.CharField(max_length=500, blank=True)
    immutable_fields = ("periodization_id",)

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(
                condition=models.Q(ends_on__gte=models.F("starts_on")), name="med_nutrition_phase_dates"
            ),
        ]
        ordering = ("starts_on", "sysid")
