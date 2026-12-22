"""Pages of the dietary survey (#31, #104): the draft opens at once, is filled in without JavaScript and is
read with the DRI.

The food search is a POST (the term never goes to the URL); every write is a POST with CSRF that
redirects back (post/redirect/get). Clinical pages answer ``Cache-Control: no-store`` and never carry
the patient's name in the title or the URL; the service records the clinical read in the chart's trail.
"""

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
from django.urls import reverse
from django.utils.translation import gettext, ngettext
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache

from applications.med_foods.service_api import FoodService, nutrients, round_output
from applications.med_patients.service_api import clinic_page, clinic_today
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from . import comparison
from .calc import dri
from .clinical_page import author, chart_writable, frame
from .quick_food import QuickFoodForm
from .service_api import SurveyItemInput, SurveyService

KINDS = (
    ("recall_24h", _("Recordatório de 24 horas")),
    ("habitual_day", _("Dia alimentar habitual")),
    ("ffq", _("Questionário de frequência alimentar")),
)
PERIODS = (("day", _("por dia")), ("week", _("por semana")), ("month", _("por mês")))
# The meals of a day in order. The stored value is the text itself, as the person reads it.
MEALS = (
    _("Café da manhã"),
    _("Lanche da manhã"),
    _("Almoço"),
    _("Lanche da tarde"),
    _("Jantar"),
    _("Ceia"),
)
MACROS = ("energy_kcal", "protein_g", "carbohydrate_g", "lipid_g")


class DetailsForm(forms.Form):
    """What the draft reports; saved apart from the foods, at the side of the page."""

    kind = forms.ChoiceField(label=_("Tipo"), choices=KINDS)
    reference_date = forms.DateField(
        label=_("Dia relatado"), required=False, widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
    )
    lactating = forms.BooleanField(label=_("Está amamentando"), required=False)

    def __init__(self, *args: Any, info: Any, **kwargs: Any) -> None:
        header = info.header
        kwargs["initial"] = {
            "kind": header.kind,
            "reference_date": header.reference_date,
            "lactating": info.life_stage == "lactation",
        }
        super().__init__(*args, **kwargs)
        # Breastfeeding only changes the reference of a female person without a pregnancy under follow-up.
        if info.sex != "female" or info.life_stage == "pregnancy":
            del self.fields["lactating"]


class ItemForm(forms.Form):
    food_ref = forms.CharField(widget=forms.HiddenInput, max_length=40)
    meal = forms.CharField(label=_("Refeição"), required=False, max_length=60, widget=forms.Select)
    quantity = forms.DecimalField(
        label=_("Quantidade"), min_value=Decimal("0.001"), max_value=Decimal(5000), decimal_places=3, localize=True
    )
    measure = forms.ChoiceField(label=_("Medida"), required=False)
    times = forms.IntegerField(label=_("Vezes"), min_value=1, max_value=50, initial=1)
    period = forms.ChoiceField(label=_("Frequência"), choices=PERIODS, initial="day")

    def __init__(self, *args, measures=(), meals=(), ffq=False, **kwargs):
        super().__init__(*args, **kwargs)
        household = [
            (
                "serving" if item.sysid is None else str(item.sysid),
                f"{item.label} ({comparison.quantity(item.grams, 'g')})",
            )
            for item in measures
        ]
        # People tell the amount in household measures: they come first, and grams stay at the end.
        self.fields["measure"].choices = [*household, ("", gettext("Gramas"))]
        if household:
            self.initial.setdefault("measure", household[0][0])
        self.fields["meal"].widget.choices = meals
        self.fields["quantity"].widget.attrs.update({"autocomplete": "off", "inputmode": "decimal"})
        names = [("meal", 4), ("quantity", 3), ("measure", 5)]
        if ffq:
            names += [("times", 3), ("period", 5)]
        else:
            del self.fields["times"]
            del self.fields["period"]
        self.sections = (("", tuple(names)),)

    def item(self) -> SurveyItemInput:
        values = self.cleaned_data
        return SurveyItemInput(
            values["food_ref"],
            values["quantity"],
            values["measure"],
            values["meal"],
            values.get("times") or 1,
            values.get("period") or "day",
        )


class SearchForm(forms.Form):
    term = forms.CharField(label=_("Alimento"), max_length=100, min_length=2)


def _survey(request: HttpRequest, survey_id: UUID) -> Any:
    try:
        return SurveyService().survey(actor=request.user, survey_id=survey_id)
    except NotFound:
        raise Http404 from None


def _nutrient_rows(info: Any) -> list[dict[str, Any]]:
    totals = dict(info.totals)
    rows = []
    for nutrient in nutrients():
        value = totals.get(nutrient.code)
        rows.append(
            {
                "code": nutrient.code,
                "label": nutrient.label,
                "unit": nutrient.unit,
                "value": comparison.quantity(round_output(nutrient.code, value), nutrient.unit)
                if value is not None
                else None,
                "incomplete": nutrient.code in info.incomplete,
            }
        )
    return rows


def _adequacy_rows(request: HttpRequest, survey_id: UUID) -> list[dict[str, Any]]:
    described = {item.code: item for item in nutrients()}
    rows = []
    for item in SurveyService().adequacy(actor=request.user, survey_id=survey_id):
        nutrient = described.get(item.nutrient)
        unit = nutrient.unit if nutrient else ""
        reference = item.rda if item.rda is not None else item.ai
        limit = item.ul if item.ul is not None else item.cdrr
        rows.append(
            {
                "item": item,
                "label": nutrient.label if nutrient else item.nutrient,
                "unit": unit,
                "intake": comparison.quantity(item.intake, unit),
                # What an intake that deviates is measured against: the limit it passed, or the recommendation.
                "against": comparison.quantity(limit if item.status in dri.EXCESSES else reference, unit),
                "deviates": item.status in dri.DEFICITS | dri.EXCESSES,
            }
        )
    return rows


def _meal_groups(info: Any) -> list[dict[str, Any]]:
    """The items meal by meal, in the order of the day; the meals with another name come after, as told."""
    order = {str(meal): index for index, meal in enumerate(MEALS)}
    groups: dict[str, dict[str, Any]] = {}
    for item in info.items:
        group = groups.setdefault(item.meal, {"name": item.meal or gettext("Sem refeição"), "items": [], "kcal": None})
        if item.energy_kcal is not None:
            group["kcal"] = (group["kcal"] or Decimal(0)) + item.energy_kcal
        group["items"].append(
            {
                "item": item,
                "amount": f"{comparison.number(item.quantity)} × {item.measure_label}"
                if item.measure_label
                else comparison.quantity(item.quantity, "g"),
                "grams": comparison.quantity(item.grams.quantize(Decimal("0.1")), "g") if item.measure_label else "",
                "frequency": f"{item.times} × {dict(PERIODS)[item.period]}" if info.header.kind == "ffq" else "",
                "energy": _kcal(item.energy_kcal),
            }
        )
    found = sorted(groups.items(), key=lambda pair: order.get(pair[0], len(order)))
    return [{**group, "kcal": _kcal(group["kcal"])} for _name, group in found]


def _kcal(value: Decimal | None) -> str:
    return comparison.quantity(round_output("energy_kcal", value), "kcal") if value is not None else "—"


def _meal_choices(info: Any, wanted: str) -> list[tuple[str, str]]:
    names = [str(meal) for meal in MEALS]
    names += [item.meal for item in info.items if item.meal]
    names += [wanted] if wanted else []
    return [("", gettext("Sem refeição")), *((name, name) for name in dict.fromkeys(names))]


def _context(
    request: HttpRequest,
    organization_id: UUID,
    info: Any,
    *,
    title: str = "",
    parents: tuple[tuple[str, str], ...] = (),
    **values: Any,
) -> dict[str, Any]:
    rows = _nutrient_rows(info)
    kind_label = str(dict(KINDS)[info.header.kind])
    return {
        **frame(
            request,
            organization_id,
            patient_id=info.header.patient_id,
            chart_id=info.header.chart_id,
            title=title or kind_label,
            parents=parents,
        ),
        "info": info,
        "kind_label": kind_label,
        "groups": _meal_groups(info),
        "nutrient_rows": rows,
        "macro_rows": [row for row in rows if row["code"] in MACROS and row["value"] is not None],
        **values,
    }


def _revision(request: HttpRequest) -> int:
    value = request.POST.get("revision", "")
    return int(value) if value.isdigit() else 0


def _errors_to_form(form: forms.Form, error: InvalidInput) -> None:
    for key, problems in error.errors.items():
        for problem in problems:
            form.add_error(key if key in form.fields else None, problem)


@never_cache
@clinic_page()
def survey_new(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """Open the draft at once: a 24-hour recall of yesterday, changed at the side of the editor when it is not.

    The address used to be a form of its own: opened without a POST it goes back to the patient's nutrition."""
    try:
        _writable, patient_id = chart_writable(request, chart_id)
    except NotFound:
        raise Http404 from None
    if request.method != "POST":
        return redirect("med_nutrition:patient_section", organization_id, patient_id)
    try:
        with transaction.atomic():
            info = SurveyService().start(
                actor=request.user,
                chart_id=chart_id,
                kind="recall_24h",
                reference_date=clinic_today(actor=request.user) - timedelta(days=1),
                idempotency_key=uuid4().hex,
            )
    except InvalidInput:
        messages.error(request, gettext("O inquérito não pôde ser aberto. Confira o cadastro do paciente."))
        return redirect("med_nutrition:patient_section", organization_id, patient_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    return redirect("med_nutrition:survey_edit", organization_id, info.header.sysid)


@never_cache
@clinic_page()
def survey_edit(request: HttpRequest, organization_id: UUID, survey_id: UUID) -> HttpResponse:
    """The draft: choose the meal, search a food (POST), give the amount; the list builds itself meal by meal."""
    service = SurveyService()
    info = _survey(request, survey_id)
    if not info.writable:
        return redirect("med_nutrition:survey", organization_id, survey_id)
    here = redirect("med_nutrition:survey_edit", organization_id, survey_id)
    action = "choose" if "choose" in request.POST else request.POST.get("action", "")
    search = SearchForm(request.POST if action == "search" else None)
    details = DetailsForm(request.POST if action == "details" else None, info=info)
    # The meal stays the one of the last food until another is chosen.
    meal = request.POST.get("meal", "")[:60] if "meal" in request.POST else (info.items[-1].meal if info.items else "")
    meals = _meal_choices(info, meal)
    hits: tuple[Any, ...] = ()
    item_form = quick_food = chosen = None
    status = 200
    try:
        if action == "search":
            if search.is_valid():
                hits = FoodService().search(actor=request.user, query=search.cleaned_data["term"], limit=20)
                if not hits:
                    quick_food = QuickFoodForm(initial={"new_name": search.cleaned_data["term"]})
            else:
                status = 400
        elif action in ("choose", "add"):
            ref = request.POST.get("choose") or request.POST.get("food_ref", "")
            measures = FoodService().measures(actor=request.user, ref=ref)
            (chosen,) = FoodService().food_vectors(actor=request.user, refs=(ref,))
            item_form = ItemForm(
                request.POST if action == "add" else None,
                measures=measures,
                meals=meals,
                ffq=info.header.kind == "ffq",
                initial={"food_ref": ref, "meal": meal, "times": 1, "period": "day"},
            )
            if action == "add":
                status = 400
                if item_form.is_valid():
                    try:
                        with transaction.atomic():
                            service.add_item(
                                actor=request.user,
                                survey_id=survey_id,
                                data=item_form.item(),
                                expected_revision=_revision(request),
                            )
                    except InvalidInput as error:
                        _errors_to_form(item_form, error)
                    else:
                        messages.success(request, gettext("Alimento incluído."))
                        return here
        elif action == "register":
            status = 400
            quick_food = QuickFoodForm(request.POST)
            if quick_food.is_valid():
                try:
                    with transaction.atomic():
                        food = quick_food.register(request.user)
                        service.add_item(
                            actor=request.user,
                            survey_id=survey_id,
                            data=SurveyItemInput(food.ref, quick_food.cleaned_data["new_servings"], "serving", meal),
                            expected_revision=_revision(request),
                        )
                except InvalidInput as error:
                    quick_food.apply_errors(error.errors)
                except Forbidden:
                    quick_food.add_error(None, gettext("Você não pode cadastrar alimentos na clínica."))
                else:
                    messages.success(request, gettext("Alimento cadastrado e incluído."))
                    return here
        elif action == "remove":
            with transaction.atomic():
                service.remove_item(
                    actor=request.user,
                    survey_id=survey_id,
                    item_id=UUID(request.POST.get("item_id", "")),
                    expected_revision=_revision(request),
                )
            messages.success(request, gettext("Alimento retirado."))
            return here
        elif action == "details":
            status = 400
            if details.is_valid():
                try:
                    with transaction.atomic():
                        service.update_details(
                            actor=request.user,
                            survey_id=survey_id,
                            kind=details.cleaned_data["kind"],
                            reference_date=details.cleaned_data["reference_date"],
                            lactating=details.cleaned_data.get("lactating", False),
                            expected_revision=_revision(request),
                        )
                except InvalidInput as error:
                    _errors_to_form(details, error)
                else:
                    messages.success(request, gettext("Dados do inquérito salvos."))
                    return here
        elif request.method == "POST":
            status = 400
    except (InvalidInput, ValueError):
        messages.error(request, gettext("Escolha um alimento da busca."))
        return here
    except Conflict:
        messages.error(request, gettext("O inquérito mudou enquanto você editava. Confira e repita."))
        return here
    except (NotFound, Forbidden):
        raise Http404 from None
    return render(
        request,
        "med_nutrition/survey_edit.html",
        _context(
            request,
            organization_id,
            info,
            search=search,
            details=details,
            hits=[{"hit": hit, "energy": _kcal(hit.energy_kcal)} for hit in hits],
            item_form=item_form,
            chosen=chosen,
            quick_food=quick_food,
            meal=meal,
            meals=meals,
            editing=True,
        ),
        status=status,
    )


@never_cache
@clinic_page()
def survey_finalize(request: HttpRequest, organization_id: UUID, survey_id: UUID) -> HttpResponse:
    info = _survey(request, survey_id)
    if not info.writable:
        return redirect("med_nutrition:survey", organization_id, survey_id)
    if request.method == "POST":
        try:
            with transaction.atomic():
                SurveyService().finalize(
                    actor=request.user,
                    survey_id=survey_id,
                    note=request.POST.get("note", ""),
                    expected_revision=_revision(request),
                )
        except InvalidInput as error:
            for problems in error.errors.values():
                for problem in problems:
                    messages.error(request, problem)
        except Conflict as error:
            messages.error(request, str(error) or gettext("O inquérito mudou enquanto você editava."))
            return redirect("med_nutrition:survey_edit", organization_id, survey_id)
        except (NotFound, Forbidden):
            raise Http404 from None
        else:
            messages.success(request, gettext("Inquérito finalizado."))
            return redirect("med_nutrition:survey", organization_id, survey_id)
    context = _context(
        request,
        organization_id,
        info,
        title=gettext("Finalizar inquérito"),
        parents=(
            (
                str(dict(KINDS)[info.header.kind]),
                reverse("med_nutrition:survey_edit", args=(organization_id, survey_id)),
            ),
        ),
        note=request.POST.get("note", ""),
    )
    foods = len(info.items)
    context["check_rows"] = [
        {
            "label": gettext("Refeições"),
            "value": ngettext("%(meals)s, com %(foods)s alimento", "%(meals)s, com %(foods)s alimentos", foods)
            % {"meals": len(context["groups"]), "foods": foods},
        },
        *context["macro_rows"],
    ]
    return render(request, "med_nutrition/survey_finalize.html", context)


@never_cache
@clinic_page()
def survey_view(request: HttpRequest, organization_id: UUID, survey_id: UUID) -> HttpResponse:
    info = _survey(request, survey_id)
    adequacy = _adequacy_rows(request, survey_id)
    return render(
        request,
        "med_nutrition/survey.html",
        _context(
            request,
            organization_id,
            info,
            adequacy_rows=adequacy,
            deviations=[row for row in adequacy if row["deviates"]],
            can_write=chart_writable(request, info.header.chart_id)[0],
            author=author(request, info.header.author_id),
        ),
    )
