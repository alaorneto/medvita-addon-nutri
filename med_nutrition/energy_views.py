"""Pages of the energy expenditure of an assessment (#26) and of the pregnancy follow-up (#27)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from django import forms
from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.views import tenant_page

from .calc.energy import ACTIVITY_FACTORS, EER_PA, mets_catalog
from .calc.pregnancy import expected_gain, gain_target
from .service_api import AssessmentService, NutritionService, PregnancyInput, PregnancyService

ACTIVITY_ROWS = 3
PA_LEVELS = (
    ("", _("Não se aplica")),
    ("sedentary", _("Sedentário")),
    ("low_active", _("Pouco ativo")),
    ("active", _("Ativo")),
    ("very_active", _("Muito ativo")),
)


class EnergyForm(forms.Form):
    bmr_formula = forms.ChoiceField(label=_("Fórmula da TMB"), widget=forms.RadioSelect)
    activity_factor = forms.DecimalField(
        label=_("Fator de atividade"),
        min_value=Decimal(1),
        max_value=Decimal("2.5"),
        decimal_places=3,
        localize=True,
        help_text=_(
            "Sedentário 1,2 · Leve 1,375 · Moderado 1,55 · Muito ativo 1,725 · Extremo 1,9. Com a EER do IOM, o fator é 1."
        ),
    )
    pa_level = forms.ChoiceField(label=_("Nível de atividade (EER do IOM)"), choices=PA_LEVELS, required=False)
    adjustment_kcal = forms.IntegerField(
        label=_("Ajuste clínico (kcal/dia)"), required=False, min_value=-3000, max_value=3000
    )
    adjustment_reason = forms.CharField(label=_("Motivo do ajuste"), required=False, max_length=120)
    target_kcal = forms.IntegerField(
        label=_("Meta energética (kcal/dia)"), required=False, min_value=300, max_value=10000
    )
    protein_g = forms.IntegerField(label=_("Proteína (g/dia)"), required=False, min_value=0, max_value=2000)
    carbohydrate_g = forms.IntegerField(label=_("Carboidrato (g/dia)"), required=False, min_value=0, max_value=2000)
    lipid_g = forms.IntegerField(label=_("Lipídio (g/dia)"), required=False, min_value=0, max_value=2000)

    def __init__(self, *args, formulas=(), validations=None, **kwargs):
        from .calc import registry

        super().__init__(*args, **kwargs)

        def validated(code: str) -> bool:
            return validations is not None and validations.get("formula", code, registry.get(code).version) is not None

        self.fields["bmr_formula"].choices = [
            (
                item.code,
                f"{item.label}" + ("" if validated(item.code) else " · " + str(_("não validada pela organização"))),
            )
            for item in formulas
            if item.available
        ]
        choices = [("", _("Nenhuma"))] + [(item.code, f"{item.label} ({item.met} MET)") for item in mets_catalog()]
        for index in range(ACTIVITY_ROWS):
            self.fields[f"activity_{index}"] = forms.ChoiceField(label=_("Atividade"), choices=choices, required=False)
            self.fields[f"minutes_{index}"] = forms.IntegerField(
                label=_("Minutos por sessão"), required=False, min_value=1, max_value=600
            )
            self.fields[f"days_{index}"] = forms.IntegerField(
                label=_("Dias por semana"), required=False, min_value=1, max_value=7
            )

    def activities(self) -> tuple[tuple[str, int, int], ...]:
        found = []
        for index in range(ACTIVITY_ROWS):
            code = self.cleaned_data.get(f"activity_{index}")
            if code:
                found.append(
                    (code, self.cleaned_data.get(f"minutes_{index}") or 0, self.cleaned_data.get(f"days_{index}") or 0)
                )
        return tuple(found)


@never_cache
@tenant_page()
def assessment_energy(request: HttpRequest, organization_id: UUID, assessment_id: UUID) -> HttpResponse:
    service = AssessmentService()
    try:
        info = service.assessment(actor=request.user, assessment_id=assessment_id)
        formulas = service.energy_formulas(
            actor=request.user, assessment_id=assessment_id, pa_level=request.POST.get("pa_level", "") or "active"
        )
    except NotFound:
        raise Http404 from None
    if not info.writable:
        return redirect("med_nutrition:assessment", organization_id, assessment_id)
    initial: dict[str, Any] = {"activity_factor": ACTIVITY_FACTORS[0][2]}
    if info.energy is not None:
        initial.update(
            bmr_formula=info.energy.bmr_formula,
            activity_factor=info.energy.activity_factor,
            target_kcal=info.energy.target_kcal,
            **dict(info.energy.target_macros),
        )
    form = EnergyForm(
        request.POST or None,
        formulas=formulas,
        initial=initial,
        validations=NutritionService().validation_status(actor=request.user),
    )
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            values = form.cleaned_data
            adjustments = ()
            if values["adjustment_kcal"]:
                adjustments = (
                    ("manual", values["adjustment_kcal"], values["adjustment_reason"] or gettext("Ajuste clínico")),
                )
            macros = tuple(
                (name, values[name]) for name in ("protein_g", "carbohydrate_g", "lipid_g") if values[name] is not None
            )
            try:
                with transaction.atomic():
                    service.set_energy(
                        actor=request.user,
                        assessment_id=assessment_id,
                        bmr_formula=values["bmr_formula"],
                        activity_factor=values["activity_factor"],
                        activities=form.activities(),
                        clinical_adjustments=adjustments,
                        target_kcal=values["target_kcal"],
                        target_macros=macros,
                        pa_level=values["pa_level"],
                        expected_revision=int(request.POST.get("revision", "0") or 0),
                    )
            except InvalidInput as error:
                for key, problems in error.errors.items():
                    for problem in problems:
                        form.add_error(key if key in form.fields else None, problem)
            except Conflict:
                messages.error(request, gettext("A avaliação mudou enquanto você editava. Confira e salve de novo."))
                return redirect("med_nutrition:assessment_energy", organization_id, assessment_id)
            except (NotFound, Forbidden):
                raise Http404 from None
            else:
                messages.success(request, gettext("Gasto energético calculado."))
                return redirect("med_nutrition:assessment_edit", organization_id, assessment_id)
    return render(
        request,
        "med_nutrition/assessment_energy.html",
        {"organization_id": organization_id, "info": info, "form": form, "formulas": formulas, "pa_levels": EER_PA},
        status=status,
    )


class PregnancyForm(forms.Form):
    lmp_date = forms.DateField(
        label=_("Data da última menstruação"), required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    ultrasound_date = forms.DateField(
        label=_("Data do ultrassom"), required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    ultrasound_weeks = forms.DecimalField(
        label=_("Semanas no ultrassom"),
        required=False,
        min_value=Decimal(4),
        max_value=Decimal(42),
        decimal_places=1,
        localize=True,
    )
    pre_pregnancy_weight_kg = forms.DecimalField(
        label=_("Peso antes da gestação (kg)"),
        min_value=Decimal(25),
        max_value=Decimal(300),
        decimal_places=1,
        localize=True,
    )
    height_cm = forms.DecimalField(
        label=_("Estatura (cm)"), min_value=Decimal(100), max_value=Decimal(220), decimal_places=1, localize=True
    )
    twins = forms.BooleanField(label=_("Gestação gemelar"), required=False)

    def data_input(self) -> PregnancyInput:
        values = self.cleaned_data
        return PregnancyInput(
            pre_pregnancy_weight_kg=values["pre_pregnancy_weight_kg"],
            height_cm=values["height_cm"],
            lmp_date=values["lmp_date"],
            ultrasound_date=values["ultrasound_date"],
            ultrasound_weeks=values["ultrasound_weeks"],
            twins=values["twins"],
        )


@never_cache
@tenant_page()
def pregnancy(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """The pregnancy follow-up of a chart: start it, correct it, end it, and the IOM gain range with the weights."""
    service = PregnancyService()
    try:
        current = service.active(actor=request.user, chart_id=chart_id)
        headers = AssessmentService().assessments(actor=request.user, chart_id=chart_id)
    except NotFound:
        raise Http404 from None
    initial = {}
    if current is not None:
        from .trail import record

        record(
            request.user,
            chart_id=chart_id,
            table="pregnancyfollowup",
            target_id=current.sysid,
            via="page_med_nutrition_pregnancy",
        )
        initial = {name: getattr(current, name) for name in PregnancyForm.base_fields}
    form = PregnancyForm(
        request.POST if request.method == "POST" and "end" not in request.POST else None, initial=initial
    )
    status = 200
    if request.method == "POST":
        status = 400
        try:
            with transaction.atomic():
                if "end" in request.POST and current is not None:
                    service.end(
                        actor=request.user,
                        pregnancy_id=current.sysid,
                        ended_on=timezone.localdate(),
                        expected_revision=current.revision,
                    )
                    messages.success(request, gettext("Acompanhamento da gestação encerrado."))
                    return redirect("med_nutrition:pregnancy", organization_id, chart_id)
                if form.is_valid():
                    if current is None:
                        service.start(
                            actor=request.user, chart_id=chart_id, data=form.data_input(), idempotency_key=uuid4().hex
                        )
                    else:
                        service.update(
                            actor=request.user,
                            pregnancy_id=current.sysid,
                            data=form.data_input(),
                            expected_revision=current.revision,
                        )
                    messages.success(request, gettext("Acompanhamento da gestação salvo."))
                    return redirect("med_nutrition:pregnancy", organization_id, chart_id)
        except InvalidInput as error:
            for key, problems in error.errors.items():
                for problem in problems:
                    form.add_error(key if key in form.fields else None, problem)
        except Conflict as error:
            form.add_error(None, str(error))
        except (NotFound, Forbidden):
            raise Http404 from None
    rows = []
    if current is not None and current.gestational_days is not None:
        target = gain_target(current.pre_pregnancy_bmi, twins=current.twins)
        start = timezone.localdate() - timedelta(days=current.gestational_days)
        for header in sorted(headers, key=lambda item: item.assessed_at):
            day = timezone.localdate(header.assessed_at)
            if header.weight_kg is None or day < start:
                continue
            weeks = (day - start).days // 7
            low, high = expected_gain(target, weeks) if target else (None, None)
            gain = header.weight_kg - current.pre_pregnancy_weight_kg
            rows.append(
                {"date": day, "weeks": weeks, "weight": header.weight_kg, "gain": gain, "low": low, "high": high}
            )
    return render(
        request,
        "med_nutrition/pregnancy.html",
        {
            "organization_id": organization_id,
            "chart_id": chart_id,
            "current": current,
            "form": form,
            "rows": rows,
            "today": timezone.localdate(),
        },
        status=status,
    )
