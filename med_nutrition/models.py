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

from skeleton.common.models import OrganizationRecord, SecuredRecord, SystemRecord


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
