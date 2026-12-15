"""Tables of the food app (docs/spec.md, "Modelo de dados").

Global reference tables (``FoodSource``, ``Food``, ``HouseholdMeasure``, ``FoodGroup``) are written
only by the load commands, in a command context. The clinic's own foods live under one container,
``FoodLibrary``, and every clinic table derives from it (``TableSpec.access_parent``). No table holds
patient data.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy

from skeleton.common.models import OrganizationRecord, SecuredRecord, SystemRecord


class SourceCode(models.TextChoices):
    """The composition tables the app knows. ``tbca`` is reserved: not loaded in this version (D-04)."""

    TACO = "taco", gettext_lazy("TACO (NEPA/Unicamp)")
    POF = "pof", gettext_lazy("POF (IBGE)")
    TBCA = "tbca", gettext_lazy("TBCA (USP/FoRC)")


LOADABLE_SOURCES = (SourceCode.TACO, SourceCode.POF)


class FoodSource(SystemRecord):
    """One loaded version of a composition table. Loading a new version never changes the rows of an old one:
    only ``is_current`` moves to the newest version of the same table."""

    code = models.CharField(max_length=8, choices=SourceCode.choices)
    version = models.CharField(max_length=40)
    name = models.CharField(max_length=120)
    citation = models.CharField(max_length=500)
    license_note = models.CharField(max_length=300, blank=True)
    loaded_at = models.DateTimeField()
    is_current = models.BooleanField(default=True)
    immutable_fields = ("code", "version", "name", "citation", "license_note", "loaded_at")

    class Meta(SystemRecord.Meta):
        constraints = SystemRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("code", "version"), name="med_foods_source_version"),
            models.UniqueConstraint(
                fields=("code",), condition=Q(is_current=True), name="med_foods_one_current_source"
            ),
        ]
        ordering = ("code", "-loaded_at")

    def __str__(self) -> str:
        return f"{self.code} {self.version}"


class Food(SystemRecord):
    """A food of a loaded table version, with its nutrients per 100 g of edible portion."""

    source = models.ForeignKey(FoodSource, on_delete=models.PROTECT, related_name="+")
    source_code = models.CharField(max_length=40)
    name = models.CharField(max_length=300)
    search_text = models.CharField(max_length=320)
    group_code = models.CharField(max_length=40, blank=True)
    nutrients = models.JSONField(default=dict)
    edible_fraction = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)
    immutable_fields = ("source_id", "source_code", "name", "search_text", "group_code", "nutrients", "edible_fraction")

    class Meta(SystemRecord.Meta):
        constraints = SystemRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("source", "source_code"), name="med_foods_food_code"),
            models.CheckConstraint(
                condition=Q(edible_fraction__isnull=True) | Q(edible_fraction__gt=0, edible_fraction__lte=1),
                name="med_foods_food_edible_fraction",
            ),
        ]
        indexes = [
            models.Index(fields=("search_text",), name="med_foods_food_search", opclasses=("varchar_pattern_ops",)),
        ]
        ordering = ("name", "source_code")


class HouseholdMeasure(SystemRecord):
    """A household measure of a global food ("colher de sopa cheia" = 15 g), loaded with the table."""

    food = models.ForeignKey(Food, on_delete=models.PROTECT, related_name="+")
    label = models.CharField(max_length=120)
    grams = models.DecimalField(max_digits=9, decimal_places=3)
    immutable_fields = ("food_id", "label", "grams")

    class Meta(SystemRecord.Meta):
        constraints = SystemRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("food", "label"), name="med_foods_measure_label"),
            models.CheckConstraint(condition=Q(grams__gt=0), name="med_foods_measure_grams"),
        ]
        ordering = ("food", "grams", "label")


class FoodGroup(SystemRecord):
    """A substitution group (cereals, legumes, fruits...) of a version of the package's group catalog."""

    code = models.CharField(max_length=40)
    name = models.CharField(max_length=120)
    exchange_basis_kcal = models.DecimalField(max_digits=7, decimal_places=1)
    catalog_version = models.CharField(max_length=20)
    is_current = models.BooleanField(default=True)
    immutable_fields = ("code", "name", "exchange_basis_kcal", "catalog_version")

    class Meta(SystemRecord.Meta):
        constraints = SystemRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("catalog_version", "code"), name="med_foods_group_code"),
            models.CheckConstraint(condition=Q(exchange_basis_kcal__gt=0), name="med_foods_group_basis"),
        ]
        ordering = ("catalog_version", "name", "code")


class FoodLibrary(SecuredRecord):
    """The clinic's food library: its own foods, labels of industrialized products and measures."""

    name = models.CharField(max_length=120)
    is_default = models.BooleanField(default=False)

    class Meta(SecuredRecord.Meta):
        constraints = SecuredRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("organization",),
                condition=Q(is_default=True, deleted_at__isnull=True),
                name="med_foods_one_default_library",
                violation_error_code="unique",
            ),
        ]
        ordering = ("-is_default", "name", "sysid")

    def __str__(self) -> str:
        return self.name


class LabelSource(models.TextChoices):
    LABEL = "label", gettext_lazy("Rótulo de industrializado")
    MANUAL = "manual", gettext_lazy("Cadastro manual")
    RECIPE = "recipe", gettext_lazy("Receita")


class CustomFood(OrganizationRecord):
    """A food of the clinic, with its nutrients per 100 g (a label is converted from the serving)."""

    library = models.ForeignKey(FoodLibrary, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=200)
    brand = models.CharField(max_length=120, blank=True)
    group_code = models.CharField(max_length=40, blank=True)
    serving_grams = models.DecimalField(max_digits=9, decimal_places=3, null=True, blank=True)
    serving_label = models.CharField(max_length=120, blank=True)
    nutrients = models.JSONField(default=dict)
    label_source = models.CharField(max_length=8, choices=LabelSource.choices, default=LabelSource.MANUAL)
    is_active = models.BooleanField(default=True)
    search_text = models.CharField(max_length=320)
    immutable_fields = ("library_id",)

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(
                condition=Q(serving_grams__isnull=True) | Q(serving_grams__gt=0), name="med_foods_custom_serving"
            ),
        ]
        ordering = ("name", "sysid")

    def __str__(self) -> str:
        return self.name


class CustomMeasure(OrganizationRecord):
    """A household measure of the clinic for a global food or one of its own (``food_ref``)."""

    library = models.ForeignKey(FoodLibrary, on_delete=models.PROTECT, related_name="+")
    food_ref = models.CharField(max_length=40)
    label = models.CharField(max_length=120)
    grams = models.DecimalField(max_digits=9, decimal_places=3)
    immutable_fields = ("library_id", "food_ref")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("library", "food_ref", "label"),
                condition=Q(deleted_at__isnull=True),
                name="med_foods_custom_measure_label",
                violation_error_code="unique",
            ),
            models.CheckConstraint(condition=Q(grams__gt=0), name="med_foods_custom_measure_grams"),
        ]
        ordering = ("food_ref", "grams", "label")


class Recipe(OrganizationRecord):
    """A recipe of the clinic (RF-21): ingredients, servings and the weight after preparation.

    ``nutrients`` is the vector per 100 g of the recipe as served, recalculated on every change of
    an ingredient; only the nutrients every ingredient has (an incomplete one is unknown). A plan
    item photographs it, so a later change of the recipe never changes an item (RN-06).
    """

    library = models.ForeignKey(FoodLibrary, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=200)
    servings = models.PositiveSmallIntegerField(default=1)
    yield_grams = models.DecimalField(max_digits=9, decimal_places=3, null=True, blank=True)
    instructions = models.TextField(blank=True)
    group_code = models.CharField(max_length=40, blank=True)
    nutrients = models.JSONField(default=dict, blank=True)
    # The weight of one serving as served (yield ÷ servings), recalculated with ``nutrients``.
    serving_grams = models.DecimalField(max_digits=9, decimal_places=3, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    search_text = models.CharField(max_length=320)
    immutable_fields = ("library_id",)

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(condition=Q(servings__gte=1), name="med_foods_recipe_servings"),
            models.CheckConstraint(
                condition=Q(yield_grams__isnull=True) | Q(yield_grams__gt=0), name="med_foods_recipe_yield"
            ),
        ]
        ordering = ("name", "sysid")

    def __str__(self) -> str:
        return self.name


class RecipeItem(OrganizationRecord):
    """An ingredient of a recipe, with the photograph of the food (name and nutrients per 100 g)."""

    recipe = models.ForeignKey(Recipe, on_delete=models.PROTECT, related_name="+")
    food_ref = models.CharField(max_length=40)
    food_name = models.CharField(max_length=300)
    nutrients = models.JSONField(default=dict, blank=True)
    grams = models.DecimalField(max_digits=9, decimal_places=3)
    position = models.PositiveSmallIntegerField(default=0)
    immutable_fields = ("recipe_id", "food_ref", "food_name", "nutrients")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(condition=Q(grams__gt=0), name="med_foods_recipe_item_grams"),
        ]
        ordering = ("position", "sysid")
