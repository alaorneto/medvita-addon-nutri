"""Pages of the energy expenditure of an assessment (#26) and of the pregnancy follow-up (#27)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from django import forms
from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache

from applications.med_patients.service_api import clinic_page, clinic_today
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.form_widgets import ChoiceCards, show_when

from . import comparison
from .calc.energy import ACTIVITY_FACTORS, INCLUDES_ACTIVITY, mets_catalog
from .clinical_page import chart_writable, frame
from .service_api import AssessmentService, NutritionService, PregnancyInput, PregnancyService

MAX_ACTIVITY_ROWS = 6
PA_LEVELS = (
    ("sedentary", _("Sedentário")),
    ("low_active", _("Pouco ativo")),
    ("active", _("Ativo")),
    ("very_active", _("Muito ativo")),
)


class EnergyForm(forms.Form):
    """The expenditure and the target of an assessment. No formula comes chosen: each shows what it gives."""

    bmr_formula = forms.ChoiceField(label=_("Fórmula da taxa basal"), widget=ChoiceCards)
    activity_factor = forms.ChoiceField(label=_("Nível de atividade"), widget=ChoiceCards, required=False)
    pa_level = forms.ChoiceField(
        label=_("Nível de atividade da fórmula EER"),
        choices=PA_LEVELS,
        required=False,
        widget=forms.RadioSelect,
        help_text=_("Vale só para a EER do IOM, que já inclui a atividade no resultado."),
    )
    target_kcal = forms.IntegerField(label=_("Energia (kcal)"), required=False, min_value=300, max_value=10000)
    protein_g = forms.IntegerField(label=_("Proteína (g)"), required=False, min_value=0, max_value=2000)
    carbohydrate_g = forms.IntegerField(label=_("Carboidrato (g)"), required=False, min_value=0, max_value=2000)
    lipid_g = forms.IntegerField(label=_("Lipídio (g)"), required=False, min_value=0, max_value=2000)
    adjustment_kcal = forms.IntegerField(
        label=_("Ajuste clínico (kcal)"),
        required=False,
        min_value=-3000,
        max_value=3000,
        help_text=_("Negativo diminui o gasto."),
    )
    adjustment_reason = forms.CharField(label=_("Motivo do ajuste"), required=False, max_length=120)

    def __init__(self, *args, formulas=(), validations=None, rows=1, last_target="", **kwargs):
        from .calc import registry

        super().__init__(*args, **kwargs)
        self.rows = rows
        available = [item for item in formulas if item.available]
        notes = {}
        for item in available:
            validated = (
                validations is not None
                and validations.get("formula", item.code, registry.get(item.code).version) is not None
            )
            note = gettext("validada pela clínica") if validated else gettext("não validada pela clínica")
            notes[item.code] = (
                f"{comparison.quantity(item.kcal, 'kcal')} · {note}" if item.kcal is not None else note.capitalize()
            )
        self.fields["bmr_formula"].choices = [(item.code, item.label) for item in available]
        self.fields["bmr_formula"].widget.descriptions = notes

        levels = [(f"{value.normalize()}", label) for _code, label, value in ACTIVITY_FACTORS]
        saved = self.initial.get("activity_factor")
        if saved is not None:
            self.initial["activity_factor"] = saved = f"{Decimal(saved).normalize():f}"
            if saved not in dict(levels):
                levels.append((saved, _("Outro fator, já salvo")))
        self.fields["activity_factor"].choices = levels
        self.fields["activity_factor"].widget.descriptions = {
            value: gettext("Fator %(factor)s") % {"factor": comparison.number(Decimal(value))}
            for value, _label in levels
        }
        multiplied = [item.code for item in available if item.code not in INCLUDES_ACTIVITY]
        if multiplied:
            show_when(self.fields["activity_factor"], "bmr_formula", *multiplied)
        if any(item.code in INCLUDES_ACTIVITY for item in available):
            show_when(self.fields["pa_level"], "bmr_formula", *sorted(INCLUDES_ACTIVITY))
        else:
            del self.fields["pa_level"]

        choices = [("", _("Nenhuma"))] + [
            (item.code, f"{item.label} ({comparison.number(item.met)} MET)") for item in mets_catalog()
        ]
        exercise = []
        for index in range(rows):
            self.fields[f"activity_{index}"] = forms.ChoiceField(label=_("Atividade"), choices=choices, required=False)
            self.fields[f"minutes_{index}"] = forms.IntegerField(
                label=_("Minutos por sessão"), required=False, min_value=1, max_value=600
            )
            self.fields[f"days_{index}"] = forms.IntegerField(
                label=_("Dias por semana"), required=False, min_value=1, max_value=7
            )
            exercise += [(f"activity_{index}", 6), (f"minutes_{index}", 3), (f"days_{index}", 3)]
        if last_target:
            self.fields["target_kcal"].help_text = last_target
        self.sections = (
            (_("Quanto a pessoa gasta"), ("bmr_formula", "activity_factor", "pa_level")),
            (_("Exercício"), tuple(exercise)),
            (
                _("Meta do dia"),
                (
                    ("target_kcal", 3),
                    ("protein_g", 3),
                    ("carbohydrate_g", 3),
                    ("lipid_g", 3),
                    ("adjustment_kcal", 4),
                    ("adjustment_reason", 8),
                ),
            ),
        )
        if "pa_level" not in self.fields:
            title, names = self.sections[0]
            self.sections = ((title, names[:-1]), *self.sections[1:])

    def clean_activity_factor(self) -> Decimal | None:
        """The chosen factor; the EER already includes the activity, so its factor is 1."""
        if self.cleaned_data.get("bmr_formula") in INCLUDES_ACTIVITY:
            return Decimal(1)
        value = self.cleaned_data.get("activity_factor")
        if not value:
            raise forms.ValidationError(_("Escolha o nível de atividade."))
        return Decimal(value)

    def parameters(self) -> dict[str, Any]:
        """What the service computes from: the valid values typed so far (all of them after ``is_valid``)."""
        values = self.cleaned_data
        activities = []
        for index in range(self.rows):
            code, minutes, days = (values.get(f"{name}_{index}") for name in ("activity", "minutes", "days"))
            if code:
                activities.append((code, minutes or 0, days or 0))
        adjustments: tuple[tuple[str, int, str], ...] = ()
        if values.get("adjustment_kcal"):
            reason = values.get("adjustment_reason") or gettext("Ajuste clínico")
            adjustments = (("manual", values["adjustment_kcal"], reason),)
        return {
            "bmr_formula": values.get("bmr_formula") or "",
            "activity_factor": values.get("activity_factor"),
            "activities": tuple(activities),
            "clinical_adjustments": adjustments,
            "target_kcal": values.get("target_kcal"),
            "pa_level": values.get("pa_level") or "",
        }

    def clean(self) -> dict[str, Any]:
        values = super().clean() or {}
        for index in range(self.rows):
            if values.get(f"activity_{index}"):
                for name in ("minutes", "days"):
                    if f"{name}_{index}" in values and not values[f"{name}_{index}"]:
                        self.add_error(f"{name}_{index}", _("Informe para esta atividade."))
        return values


def _saved_energy(energy: Any) -> tuple[dict[str, Any], int]:
    """The saved expenditure as the initial of the form, with the rows of exercise it needs."""
    if energy is None:
        return {}, 1
    initial: dict[str, Any] = {
        "bmr_formula": energy.bmr_formula,
        "activity_factor": energy.activity_factor,
        "target_kcal": energy.target_kcal,
        **dict(energy.target_macros),
    }
    for index, (code, _label, _met, minutes, days) in enumerate(energy.activities):
        initial.update({f"activity_{index}": code, f"minutes_{index}": minutes, f"days_{index}": days})
    # The pregnancy's addition is put in by the service each time: only the person's own adjustment comes back.
    manual = next((item for item in energy.clinical_adjustments if item[0] == "manual"), None)
    if manual is not None:
        initial.update(adjustment_kcal=manual[1], adjustment_reason=manual[2])
    return initial, max(1, len(energy.activities))


def _posted_rows(request: HttpRequest) -> int:
    rows = [int(name[9:]) + 1 for name in request.POST if name.startswith("activity_") and name[9:].isdigit()]
    return min(max(rows, default=1), MAX_ACTIVITY_ROWS)


def _energy_result(request: HttpRequest, assessment_id: UUID, parameters: dict[str, Any]) -> dict[str, Any]:
    """The "Resultado" card: the parts computed by the service that saves them, or why there are none yet."""
    if not parameters["bmr_formula"] or parameters["activity_factor"] is None:
        return {"result": None, "result_problem": ""}
    try:
        result = AssessmentService().energy_preview(actor=request.user, assessment_id=assessment_id, **parameters)
    except InvalidInput as error:
        return {"result": None, "result_problem": next(iter(error.errors.values()))[0]}
    except (NotFound, Forbidden, Conflict):
        raise Http404 from None
    change = ""
    if result.target_kcal:
        change = comparison.change(Decimal(result.target_kcal - result.tee_kcal), "kcal")
    return {"result": result, "result_problem": "", "target_change": change}


@never_cache
@clinic_page()
def assessment_energy(request: HttpRequest, organization_id: UUID, assessment_id: UUID) -> HttpResponse:
    """The expenditure and the target of a draft; while one fills it in, the page posts itself with
    ``action=preview`` and swaps the "Resultado" card, saving nothing."""
    from .assessment_views import _day, _parent, _revision

    service = AssessmentService()
    pa_level = request.POST.get("pa_level", "") or "active"
    try:
        info = service.assessment(actor=request.user, assessment_id=assessment_id)
        formulas = service.energy_formulas(
            actor=request.user,
            assessment_id=assessment_id,
            pa_level=pa_level if pa_level in dict(PA_LEVELS) else "active",
        )
    except NotFound:
        raise Http404 from None
    if not info.writable:
        return redirect("med_nutrition:assessment", organization_id, assessment_id)
    initial, rows = _saved_energy(info.energy)
    action = request.POST.get("action", "")
    data = None
    if request.method == "POST":
        rows = _posted_rows(request)
        data = request.POST
        if action == "add_activity":
            # One more row of exercise, keeping what was typed: nothing is saved and nothing is refused yet.
            initial, data = {name: request.POST.get(name, "") for name in request.POST}, None
            rows = min(rows + 1, MAX_ACTIVITY_ROWS)
            initial["activity_factor"] = initial.get("activity_factor") or None
    last_target = ""
    if action != "preview":
        previous = service.previous(actor=request.user, assessment_id=assessment_id)
        if previous is not None and previous.target_kcal:
            last_target = gettext("A última meta foi de %(kcal)s kcal, em %(date)s.") % {
                "kcal": comparison.number(previous.target_kcal),
                "date": _day(previous.target_at),
            }
    form = EnergyForm(
        data,
        formulas=formulas,
        initial=initial,
        rows=rows,
        last_target=last_target,
        validations=NutritionService().validation_status(actor=request.user),
    )
    if action == "preview":
        form.is_valid()
        return render(
            request,
            "med_nutrition/_energy_result.html",
            _energy_result(request, assessment_id, form.parameters()),
        )
    status = 200
    if data is not None:
        status = 400
        if form.is_valid():
            macros = tuple(
                (name, form.cleaned_data[name])
                for name in ("protein_g", "carbohydrate_g", "lipid_g")
                if form.cleaned_data[name] is not None
            )
            try:
                with transaction.atomic():
                    service.set_energy(
                        actor=request.user,
                        assessment_id=assessment_id,
                        target_macros=macros,
                        expected_revision=_revision(request),
                        **form.parameters(),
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
                messages.success(request, gettext("Gasto e meta salvos."))
                return redirect("med_nutrition:assessment_edit", organization_id, assessment_id)
        parameters = form.parameters()
    else:
        # The same code answers for what is already saved: the form reads its own initial values.
        shown = EnergyForm(
            {name: value for name, value in form.initial.items() if value is not None},
            formulas=formulas,
            rows=rows,
            initial={"activity_factor": form.initial.get("activity_factor")},
        )
        shown.is_valid()
        parameters = shown.parameters()
    return render(
        request,
        "med_nutrition/assessment_energy.html",
        {
            **frame(
                request,
                organization_id,
                patient_id=info.header.patient_id,
                chart_id=info.header.chart_id,
                title=gettext("Gasto e meta"),
                parents=_parent(organization_id, info),
            ),
            "info": info,
            "form": form,
            "unavailable": [item for item in formulas if not item.available],
            "can_add_row": rows < MAX_ACTIVITY_ROWS,
            **_energy_result(request, assessment_id, parameters),
        },
        status=status,
    )


class PregnancyForm(forms.Form):
    lmp_date = forms.DateField(
        label=_("Última menstruação"), required=False, widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
    )
    ultrasound_date = forms.DateField(
        label=_("Ultrassom"), required=False, widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
    )
    ultrasound_weeks = forms.DecimalField(
        label=_("Semanas no ultrassom"),
        required=False,
        min_value=Decimal(4),
        max_value=Decimal(42),
        decimal_places=1,
        localize=True,
    )
    sections = (
        (
            "",
            (
                ("lmp_date", 4),
                ("ultrasound_date", 4),
                ("ultrasound_weeks", 4),
                ("pre_pregnancy_weight_kg", 4),
                ("height_cm", 4),
                ("twins", 4),
            ),
        ),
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


SITUATIONS = {
    "below": _("abaixo da faixa"),
    "within": _("dentro da faixa"),
    "above": _("acima da faixa"),
}


def pregnancy_sentence(current: Any, last: Any) -> str:
    """ "24 semanas, 2º trimestre. Ganho de 5,5 kg, dentro da faixa.": where the pregnancy is, in one line."""
    if current is None or current.gestational_days is None:
        return ""
    weeks = gettext("%(weeks)s semanas") % {"weeks": current.gestational_days // 7}
    text = gettext("%(weeks)s, %(trimester)sº trimestre.") % {"weeks": weeks, "trimester": current.trimester[-1:]}
    if last is None:
        return text
    if last.gain_kg < 0:
        gain = gettext("Perda de %(weight)s") % {"weight": comparison.quantity(abs(last.gain_kg), "kg")}
    else:
        gain = gettext("Ganho de %(weight)s") % {"weight": comparison.quantity(last.gain_kg, "kg")}
    if last.situation:
        gain = gettext("%(gain)s, %(situation)s") % {"gain": gain, "situation": SITUATIONS[last.situation]}
    return f"{text} {gain}."


@never_cache
@clinic_page()
def pregnancy(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """The pregnancy follow-up of a chart: start it, correct its dating, and the IOM gain range with the weights."""
    service = PregnancyService()
    try:
        current = service.active(actor=request.user, chart_id=chart_id)
        writable, patient_id = chart_writable(request, chart_id)
    except NotFound:
        raise Http404 from None
    initial = {}
    weighings: tuple[Any, ...] = ()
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
        weighings = service.weighings(actor=request.user, pregnancy_id=current.sysid)
    form = PregnancyForm(request.POST if request.method == "POST" else None, initial=initial)
    status = 200
    if request.method == "POST":
        status = 400
        try:
            with transaction.atomic():
                if form.is_valid():
                    if current is None:
                        service.start(
                            actor=request.user, chart_id=chart_id, data=form.data_input(), idempotency_key=uuid4().hex
                        )
                    else:
                        revision = request.POST.get("revision", "")
                        service.update(
                            actor=request.user,
                            pregnancy_id=current.sysid,
                            data=form.data_input(),
                            expected_revision=int(revision) if revision.isdigit() else current.revision,
                        )
                    messages.success(request, gettext("Datação da gestação salva."))
                    return redirect("med_nutrition:pregnancy", organization_id, chart_id)
        except InvalidInput as error:
            for key, problems in error.errors.items():
                for problem in problems:
                    form.add_error(key if key in form.fields else None, problem)
        except Conflict:
            form.add_error(None, gettext("O acompanhamento mudou enquanto você editava. Confira e salve de novo."))
        except (NotFound, Forbidden):
            raise Http404 from None
    last = weighings[-1] if weighings else None
    return render(
        request,
        "med_nutrition/pregnancy.html",
        {
            **frame(
                request,
                organization_id,
                patient_id=patient_id,
                chart_id=chart_id,
                title=gettext("Acompanhamento da gestação"),
            ),
            "chart_id": chart_id,
            "current": current,
            "form": form,
            "writable": writable,
            "last": last,
            "sentence": pregnancy_sentence(current, last),
            "rows": [
                {
                    "item": item,
                    "weeks": item.gestational_days // 7,
                    "weight": comparison.quantity(item.weight_kg, "kg"),
                    "gain": comparison.signed(item.gain_kg, "kg"),
                    "expected": gettext("%(low)s a %(high)s kg")
                    % {
                        "low": comparison.number(item.expected_low_kg),
                        "high": comparison.number(item.expected_high_kg),
                    }
                    if item.expected_low_kg is not None
                    else "—",
                }
                for item in reversed(weighings)
            ],
        },
        status=status,
    )


class PregnancyEndForm(forms.Form):
    ended_on = forms.DateField(
        label=_("Data do fim da gestação"),
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
        help_text=_("Até hoje."),
    )


@never_cache
@clinic_page()
def pregnancy_end(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """The confirmation that ends the follow-up, with the day the pregnancy ended (today when nobody changes it)."""
    service = PregnancyService()
    try:
        current = service.active(actor=request.user, chart_id=chart_id)
        writable, patient_id = chart_writable(request, chart_id)
    except NotFound:
        raise Http404 from None
    if current is None or not writable:
        return redirect("med_nutrition:pregnancy", organization_id, chart_id)
    today: date = clinic_today(actor=request.user)
    form = PregnancyEndForm(request.POST if request.method == "POST" else None, initial={"ended_on": today})
    form.fields["ended_on"].widget.attrs["max"] = today.isoformat()
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            revision = request.POST.get("revision", "")
            try:
                with transaction.atomic():
                    service.end(
                        actor=request.user,
                        pregnancy_id=current.sysid,
                        ended_on=form.cleaned_data["ended_on"],
                        expected_revision=int(revision) if revision.isdigit() else 0,
                    )
            except InvalidInput as error:
                for key, problems in error.errors.items():
                    for problem in problems:
                        form.add_error(key if key in form.fields else None, problem)
            except Conflict:
                messages.error(request, gettext("O acompanhamento mudou enquanto você confirmava. Confira de novo."))
                return redirect("med_nutrition:pregnancy", organization_id, chart_id)
            except (NotFound, Forbidden):
                raise Http404 from None
            else:
                messages.success(request, gettext("Acompanhamento da gestação encerrado."))
                return redirect("med_nutrition:patient_section", organization_id, patient_id)
    return render(
        request,
        "med_nutrition/pregnancy_end.html",
        {
            **frame(
                request,
                organization_id,
                patient_id=patient_id,
                chart_id=chart_id,
                title=gettext("Encerrar o acompanhamento"),
                parents=(
                    (
                        gettext("Acompanhamento da gestação"),
                        reverse("med_nutrition:pregnancy", args=(organization_id, chart_id)),
                    ),
                ),
            ),
            "chart_id": chart_id,
            "current": current,
            "form": form,
        },
        status=status,
    )
