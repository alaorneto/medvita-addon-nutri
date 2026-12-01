"""Pages of the dietary survey (#31): start, edit without JavaScript, finalize and read with the DRI.

The food search is a POST (the term never goes to the URL); every action is a POST with CSRF that
redirects back (post/redirect/get). Clinical pages answer ``Cache-Control: no-store`` and never carry
the patient's name in the title or the URL; the service records the clinical read in the chart's trail.
"""

from __future__ import annotations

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

from applications.med_foods.service_api import FoodService, nutrients, round_output
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.views import tenant_page

from .calc import dri
from .service_api import SurveyItemInput, SurveyService

KINDS = (
    ("recall_24h", _("Recordatório de 24 horas")),
    ("habitual_day", _("Dia alimentar habitual")),
    ("ffq", _("Questionário de frequência alimentar")),
)
PERIODS = (("day", _("por dia")), ("week", _("por semana")), ("month", _("por mês")))
BADGES = {
    dri.INADEQUATE: "badge-danger badge-dot",
    dri.ATTENTION: "badge-warning badge-dot",
    dri.ADEQUATE: "badge-success badge-dot",
    dri.AI_REACHED: "badge-success badge-dot",
    dri.ABOVE_UL: "badge-danger badge-dot",
    dri.ABOVE_CDRR: "badge-warning badge-dot",
}


class SurveyStartForm(forms.Form):
    kind = forms.ChoiceField(label=_("Tipo de inquérito"), choices=KINDS, widget=forms.RadioSelect)
    reference_date = forms.DateField(
        label=_("Dia a que se refere"),
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text=_("No recordatório de 24 horas, o dia relatado."),
    )
    lactating = forms.BooleanField(label=_("Lactante"), required=False)


class ItemForm(forms.Form):
    food_ref = forms.CharField(widget=forms.HiddenInput, max_length=40)
    quantity = forms.DecimalField(
        label=_("Quantidade"), min_value=Decimal("0.001"), max_value=Decimal(5000), decimal_places=3, localize=True
    )
    measure = forms.ChoiceField(label=_("Medida"), required=False)
    meal = forms.CharField(label=_("Refeição"), required=False, max_length=60)
    times = forms.IntegerField(label=_("Vezes"), min_value=1, max_value=50, initial=1)
    period = forms.ChoiceField(label=_("Frequência"), choices=PERIODS, initial="day")

    def __init__(self, *args, measures=(), ffq=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["measure"].choices = [("", gettext("Gramas"))] + [
            ("serving" if item.sysid is None else str(item.sysid), f"{item.label} ({item.grams.normalize()} g)")
            for item in measures
        ]
        if not ffq:
            del self.fields["times"]
            del self.fields["period"]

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
    term = forms.CharField(label=_("Buscar alimento"), max_length=100, min_length=2)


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
                "label": nutrient.label,
                "unit": nutrient.unit,
                "value": round_output(nutrient.code, value) if value is not None else None,
                "incomplete": nutrient.code in info.incomplete,
            }
        )
    return rows


def _adequacy_rows(request: HttpRequest, survey_id: UUID) -> list[dict[str, Any]]:
    described = {item.code: item for item in nutrients()}
    rows = []
    for item in SurveyService().adequacy(actor=request.user, survey_id=survey_id):
        nutrient = described.get(item.nutrient)
        rows.append(
            {
                "item": item,
                "label": nutrient.label if nutrient else item.nutrient,
                "unit": nutrient.unit if nutrient else "",
                "status_label": dri.STATUS_LABELS[item.status],
                "badge": BADGES.get(item.status, "badge-neutral"),
            }
        )
    return rows


def _errors_to_form(form: forms.Form, error: InvalidInput) -> None:
    for key, problems in error.errors.items():
        for problem in problems:
            form.add_error(key if key in form.fields else None, problem)


@never_cache
@tenant_page()
def survey_new(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    form = SurveyStartForm(request.POST or None, initial={"kind": "recall_24h"})
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            values = form.cleaned_data
            try:
                with transaction.atomic():
                    info = SurveyService().start(
                        actor=request.user,
                        chart_id=chart_id,
                        kind=values["kind"],
                        reference_date=values["reference_date"],
                        lactating=values["lactating"],
                        idempotency_key=uuid4().hex,
                    )
            except InvalidInput as error:
                _errors_to_form(form, error)
            except (NotFound, Forbidden):
                raise Http404 from None
            else:
                return redirect("med_nutrition:survey_edit", organization_id, info.header.sysid)
    elif not _chart_readable(request, chart_id):
        raise Http404
    return render(
        request,
        "med_nutrition/survey_new.html",
        {"organization_id": organization_id, "chart_id": chart_id, "form": form, "today": timezone.localdate()},
        status=status,
    )


def _chart_readable(request: HttpRequest, chart_id: UUID) -> bool:
    try:
        SurveyService().surveys(actor=request.user, chart_id=chart_id)
    except NotFound:
        return False
    return True


@never_cache
@tenant_page()
def survey_edit(request: HttpRequest, organization_id: UUID, survey_id: UUID) -> HttpResponse:
    """The draft: search a food (POST), choose it, give the amount and the measure, remove items, finalize."""
    service = SurveyService()
    info = _survey(request, survey_id)
    if not info.writable:
        return redirect("med_nutrition:survey", organization_id, survey_id)
    ffq = info.header.kind == "ffq"
    action = request.POST.get("action", "")
    search = SearchForm(request.POST if action == "search" else None)
    hits: tuple[Any, ...] = ()
    item_form = None
    chosen = None
    status = 200
    revision = int(request.POST.get("revision", "0") or 0) if request.method == "POST" else info.header.revision
    try:
        if action == "search":
            if search.is_valid():
                hits = FoodService().search(actor=request.user, query=search.cleaned_data["term"], limit=20)
                if not hits:
                    search.add_error("term", gettext("Nenhum alimento encontrado."))
            else:
                status = 400
        elif action in ("choose", "add"):
            ref = request.POST.get("food_ref", "")
            measures = FoodService().measures(actor=request.user, ref=ref)
            (chosen,) = FoodService().food_vectors(actor=request.user, refs=(ref,))
            item_form = ItemForm(
                request.POST if action == "add" else None,
                measures=measures,
                ffq=ffq,
                initial={"food_ref": ref, "times": 1, "period": "day"},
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
                                expected_revision=revision,
                            )
                    except InvalidInput as error:
                        _errors_to_form(item_form, error)
                    else:
                        messages.success(request, gettext("Alimento incluído."))
                        return redirect("med_nutrition:survey_edit", organization_id, survey_id)
        elif action == "remove":
            with transaction.atomic():
                service.remove_item(
                    actor=request.user,
                    survey_id=survey_id,
                    item_id=UUID(request.POST.get("item_id", "")),
                    expected_revision=revision,
                )
            messages.success(request, gettext("Alimento retirado."))
            return redirect("med_nutrition:survey_edit", organization_id, survey_id)
        elif request.method == "POST":
            status = 400
    except (InvalidInput, ValueError):
        messages.error(request, gettext("Escolha um alimento da busca."))
        return redirect("med_nutrition:survey_edit", organization_id, survey_id)
    except Conflict:
        messages.error(request, gettext("O inquérito mudou enquanto você editava. Confira e repita."))
        return redirect("med_nutrition:survey_edit", organization_id, survey_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    return render(
        request,
        "med_nutrition/survey_edit.html",
        {
            "organization_id": organization_id,
            "info": info,
            "kind_label": dict(KINDS)[info.header.kind],
            "search": search,
            "hits": hits,
            "item_form": item_form,
            "chosen": chosen,
            "nutrient_rows": _nutrient_rows(info),
            "periods": dict(PERIODS),
        },
        status=status,
    )


@never_cache
@tenant_page()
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
                    expected_revision=int(request.POST.get("revision", "0") or 0),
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
    return render(
        request,
        "med_nutrition/survey_finalize.html",
        {
            "organization_id": organization_id,
            "info": info,
            "kind_label": dict(KINDS)[info.header.kind],
            "nutrient_rows": _nutrient_rows(info),
            "periods": dict(PERIODS),
        },
    )


@never_cache
@tenant_page()
def survey_view(request: HttpRequest, organization_id: UUID, survey_id: UUID) -> HttpResponse:
    info = _survey(request, survey_id)
    return render(
        request,
        "med_nutrition/survey.html",
        {
            "organization_id": organization_id,
            "info": info,
            "kind_label": dict(KINDS)[info.header.kind],
            "nutrient_rows": _nutrient_rows(info),
            "adequacy_rows": _adequacy_rows(request, survey_id),
            "periods": dict(PERIODS),
            "dri_checked": dri.CHECKED,
        },
    )
