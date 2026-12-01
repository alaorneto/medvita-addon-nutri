"""Section types of the clinical nutrition app in the encounters of the chart (RF-03), registered in ``ready()``.

The records app validates, stores and seals them: their values are chart content, under the
archive's confidentiality and the records' redacted audit. A changed type is a new version, and the
old ones keep validating the encounters written with them (rule of the records app).
"""

from __future__ import annotations

from django.utils.translation import gettext_lazy as _

ANAMNESIS = "med_nutrition.nutrition_anamnesis"
SUMMARY = "med_nutrition.assessment_summary"

BOWEL = (
    ("regular", _("Regular")),
    ("constipated", _("Constipado")),
    ("loose", _("Diarreico")),
    ("alternating", _("Alternado")),
)
APPETITE = (("low", _("Diminuído")), ("normal", _("Normal")), ("high", _("Aumentado")))
CHEWING = (("normal", _("Normal")), ("difficult", _("Com dificuldade")), ("fast", _("Rápida")))
HABIT = (("never", _("Não")), ("former", _("Ex-usuário")), ("occasional", _("Ocasional")), ("daily", _("Diário")))


def anamnesis_type():
    from applications.med_records.service_api import SectionField, SectionType

    return SectionType(
        ANAMNESIS,
        _("Anamnese nutricional"),
        (
            SectionField("bowel_habit", _("Hábito intestinal"), "choice", choices=BOWEL),
            SectionField("water_intake_ml", _("Ingestão hídrica"), "integer", unit="ml/dia", min=0, max=10000),
            SectionField("appetite", _("Apetite"), "choice", choices=APPETITE),
            SectionField("chewing", _("Mastigação"), "choice", choices=CHEWING),
            SectionField("diet_history", _("Histórico de dietas"), "long_text"),
            SectionField("physical_activity", _("Atividade física"), "long_text"),
            SectionField("sleep_hours", _("Sono"), "decimal", unit="h/noite", min=0, max=24),
            SectionField("supplement_use", _("Uso de suplementos"), "long_text"),
            SectionField("alcohol", _("Álcool"), "choice", choices=HABIT),
            SectionField("smoking", _("Tabagismo"), "choice", choices=HABIT),
        ),
        version=1,
        has_text=True,
    )


def summary_type():
    from applications.med_records.service_api import SectionField, SectionType

    return SectionType(
        SUMMARY,
        _("Resumo da avaliação nutricional"),
        (
            SectionField("weight_kg", _("Peso"), "decimal", unit="kg", min=0.3, max=500),
            SectionField("height_cm", _("Estatura"), "decimal", unit="cm", min=20, max=260),
            SectionField("bmi", _("IMC"), "decimal", unit="kg/m²", min=1, max=200),
            SectionField("bmi_class", _("Classificação do IMC"), "text"),
            SectionField("fat_percent", _("Gordura corporal"), "decimal", unit="%", min=0, max=80),
            SectionField("fat_protocol", _("Protocolo da composição corporal"), "text"),
            SectionField("bmr_kcal", _("Taxa metabólica basal"), "integer", unit="kcal", min=0, max=10000),
            SectionField("bmr_formula", _("Fórmula da TMB"), "text"),
            SectionField("tee_kcal", _("Gasto energético total"), "integer", unit="kcal", min=0, max=15000),
            SectionField("target_kcal", _("Meta energética"), "integer", unit="kcal", min=0, max=15000),
        ),
        version=1,
        has_text=True,
    )


def register() -> None:
    from applications.med_records.service_api import register_section_type

    register_section_type(anamnesis_type())
    register_section_type(summary_type())


# The encounter templates a professional may create for the specialty (``NutritionService.create_templates``).
TEMPLATES = (
    (_("Consulta de nutrologia"), _("Nutrologia")),
    (_("Consulta de nutrição"), _("Nutrição")),
)
