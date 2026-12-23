"""States and markers of the nutrition screens in the core's visual vocabulary (#71).

Registered in ``AppConfig.ready()`` and read by the core filters, never written as a badge by hand:
``{{ item.status|status_badge:"med_nutrition.plan" }}`` and ``{{ "allergy"|marker:"med_nutrition.alert" }}``.
The tones are the five fixed ones of the base (``success`` done, ``brand`` in progress, ``warning``
needs attention, ``danger`` failed or out of bounds, ``neutral`` draft or closed); a code missing from
a domain renders neutral.
"""

from django.utils.translation import gettext_lazy as _

from skeleton.web.vocabulary import register_marker, register_status

from .calc import dri

DRAFT = (_("Rascunho"), "neutral")

STATES = {
    "med_nutrition.assessment": {"draft": DRAFT, "final": (_("Finalizada"), "success")},
    "med_nutrition.plan": {
        "draft": DRAFT,
        "final": (_("Finalizado"), "success"),
        "published": (_("Publicado"), "success"),
        "archived": (_("Arquivado"), "neutral"),
    },
    # How a plan is read in the patient's list (#104): a finalized plan by its validity and its successor.
    "med_nutrition.plan_use": {
        "draft": DRAFT,
        "current": (_("Vigente"), "success"),
        "future": (_("A começar"), "brand"),
        "expired": (_("Vencido"), "warning"),
        "superseded": (_("Substituído"), "neutral"),
        "archived": (_("Arquivado"), "neutral"),
    },
    # A meal plan template or a product of the clinic: offered in the forms or kept only for what already uses it.
    "med_nutrition.template": {"active": (_("Em uso"), "success"), "inactive": (_("Fora de uso"), "neutral")},
    "med_nutrition.prescription": {"draft": DRAFT, "issued": (_("Emitida"), "success")},
    "med_nutrition.survey": {"draft": DRAFT, "final": (_("Finalizado"), "success")},
    # A formula or reference data confirmed by a professional of the organization (G1, 2026-12-15).
    # An item the organization added to the list (#89).
    "med_nutrition.custom_item": {"active": (_("Ativo"), "success"), "inactive": (_("Desativado"), "neutral")},
    # The training periodization and its current phase (#95).
    "med_nutrition.periodization": {
        "active": (_("Em andamento"), "success"),
        "ended": (_("Encerrada"), "neutral"),
        "current": (_("Vigente"), "brand"),
        "next": (_("A seguir"), "neutral"),
        "past": (_("Concluída"), "neutral"),
    },
    # A weighing against the IOM range of its gestational age (#104).
    "med_nutrition.gain": {
        "below": (_("Abaixo da faixa"), "warning"),
        "within": (_("Dentro da faixa"), "success"),
        "above": (_("Acima da faixa"), "warning"),
    },
    # What the clinic still has to decide before using the app (#104, Configuração > Nutrição).
    "med_nutrition.setting": {
        "todo": (_("Falta fazer"), "danger"),
        "partial": (_("Falta concluir"), "warning"),
        "optional": (_("Opcional"), "neutral"),
        "done": (_("Feito"), "success"),
    },
    "med_nutrition.validation": {
        "validated": (_("Validado pela clínica"), "success"),
        "not_validated": (_("Não validado pela clínica"), "warning"),
    },
    # Adequacy of an intake against the DRI: below the EAR or above the UL is out of bounds, between
    # the EAR and the RDA or above the CDRR needs attention, no reference says nothing.
    "med_nutrition.dri": {
        dri.INADEQUATE: (dri.STATUS_LABELS[dri.INADEQUATE], "danger"),
        dri.ATTENTION: (dri.STATUS_LABELS[dri.ATTENTION], "warning"),
        dri.ADEQUATE: (dri.STATUS_LABELS[dri.ADEQUATE], "success"),
        dri.AI_REACHED: (dri.STATUS_LABELS[dri.AI_REACHED], "success"),
        dri.AI_BELOW: (dri.STATUS_LABELS[dri.AI_BELOW], "neutral"),
        dri.ABOVE_UL: (dri.STATUS_LABELS[dri.ABOVE_UL], "danger"),
        dri.ABOVE_CDRR: (dri.STATUS_LABELS[dri.ABOVE_CDRR], "warning"),
        dri.INCOMPLETE: (dri.STATUS_LABELS[dri.INCOMPLETE], "neutral"),
        dri.NO_REFERENCE: (dri.STATUS_LABELS[dri.NO_REFERENCE], "neutral"),
    },
}

MARKERS = {
    # An alert of a plan item: only the serious allergy asks for a confirmation before the finalization.
    "med_nutrition.alert": {
        "allergy_serious": (_("Alergia grave"), "danger"),
        "allergy": (_("Alergia"), "warning"),
        "intolerance": (_("Intolerância"), "warning"),
        "restriction": (_("Restrição"), "warning"),
        # A food found by a search that has something the patient avoids.
        "avoided": (_("O paciente evita"), "warning"),
    },
    # A daily dose out of the bounds of the prescription (``DoseAlertInfo.kind``).
    "med_nutrition.dose": {
        "ul": (_("Acima do limite"), "danger"),
        "above_range": (_("Acima da faixa"), "warning"),
        "below_range": (_("Abaixo da faixa"), "warning"),
    },
    # An item of a prescription that the organization's selection does not allow this professional.
    "med_nutrition.scope": {
        "outside": (_("Fora do que você pode prescrever"), "danger"),
        "custom": (_("Próprio da clínica"), "neutral"),
    },
}


def register() -> None:
    for domain, states in STATES.items():
        register_status(domain, states)
    for domain, markers in MARKERS.items():
        register_marker(domain, markers)
