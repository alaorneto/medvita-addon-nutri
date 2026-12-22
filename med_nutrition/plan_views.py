"""Pages of the meal plan (#34 to #38): every read and write goes through ``PlanService``/``TemplateService``.

The editor works without JavaScript: each action is a POST with CSRF that redirects back, the food
search is a POST (the term never reaches the URL) and "Recalcular" saves the quantities typed.
With ``static/med_nutrition/med_nutrition.js`` the same POST, sent with ``X-Requested-With``,
answers only the totals fragment, which the script swaps in. Clinical pages answer ``no-store`` and
never carry the patient's name in the title or the URL.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID, uuid4

from django import forms
from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from applications.med_foods.service_api import FoodService, nutrients, round_output
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound, ServiceError
from skeleton.web.views import tenant_page

from .calc import dri
from .service_api import AssessmentService, PlanItemInput, PlanService, TemplateService

KINDS = (("calculated", _("Calculado (refeições com alimentos e totais)")), ("free", _("Livre (texto por refeição)")))
SOURCES = (("", _("Qualquer tabela")), ("taco", "TACO"), ("pof", "POF"))
MACROS = (
    ("protein_g", _("Proteína (g/dia)")),
    ("carbohydrate_g", _("Carboidrato (g/dia)")),
    ("lipid_g", _("Lipídio (g/dia)")),
)
HEADLINE = ("energy_kcal", "protein_g", "carbohydrate_g", "lipid_g", "fiber_g", "sodium_mg")


def _plan(request: HttpRequest, plan_id: UUID) -> Any:
    try:
        return PlanService().plan(actor=request.user, plan_id=plan_id)
    except NotFound:
        raise Http404 from None


def _revision(request: HttpRequest) -> int:
    try:
        return int(request.POST.get("revision", "0") or 0)
    except ValueError:
        return 0


def _decimal(value: str) -> Decimal | None:
    try:
        number = Decimal(str(value).strip().replace(".", "").replace(",", ".") if "," in str(value) else str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _totals_context(request: HttpRequest, info: Any) -> dict[str, Any]:
    totals = PlanService().totals(actor=request.user, plan_id=info.header.sysid)
    described = {item.code: item for item in nutrients()}
    day = dict(totals.day)
    percent = dict(totals.target_percent)
    share = dict(totals.energy_share)
    headline = []
    for code in HEADLINE:
        nutrient = described[code]
        value = day.get(code)
        headline.append(
            {
                "label": nutrient.label,
                "unit": nutrient.unit,
                "value": round_output(code, value) if value is not None else None,
                "percent": percent.get(code),
                "share": share.get(code),
                "incomplete": code in totals.incomplete,
            }
        )
    meals = [
        {
            "meal_id": meal.meal_id,
            "label": meal.label,
            "energy": round_output("energy_kcal", dict(meal.values)["energy_kcal"])
            if "energy_kcal" in dict(meal.values)
            else None,
        }
        for meal in totals.meals
    ]
    dri_rows = [
        {
            "item": item,
            "label": described[item.nutrient].label if item.nutrient in described else item.nutrient,
            "unit": described[item.nutrient].unit if item.nutrient in described else "",
        }
        for item in totals.dri
        if item.status in dri.DEFICITS | dri.EXCESSES
    ]
    return {"totals": totals, "headline": headline, "meal_totals": meals, "dri_rows": dri_rows}


def _errors(request: HttpRequest, error: InvalidInput) -> None:
    for problems in error.errors.values():
        for problem in problems:
            messages.error(request, problem)


# ---------------------------------------------------------------------------------------------- new plan


class PlanNewForm(forms.Form):
    kind = forms.ChoiceField(label=_("Tipo de plano"), choices=KINDS, widget=forms.RadioSelect, initial="calculated")
    title = forms.CharField(label=_("Título"), max_length=120, required=False)
    food_source = forms.ChoiceField(label=_("Tabela de alimentos"), choices=SOURCES, required=False)
    targets_from = forms.ChoiceField(label=_("Metas"), required=False)
    target_kcal = forms.IntegerField(
        label=_("Meta energética (kcal/dia)"), required=False, min_value=300, max_value=10000
    )
    protein_g = forms.IntegerField(label=_("Proteína (g/dia)"), required=False, min_value=0, max_value=2000)
    carbohydrate_g = forms.IntegerField(label=_("Carboidrato (g/dia)"), required=False, min_value=0, max_value=2000)
    lipid_g = forms.IntegerField(label=_("Lipídio (g/dia)"), required=False, min_value=0, max_value=2000)
    starts_on = forms.DateField(
        label=_("Início"), required=False, widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
    )
    ends_on = forms.DateField(
        label=_("Fim"), required=False, widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
    )
    training_phase = forms.UUIDField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, energy_choices=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["targets_from"].choices = [("", gettext("Digitadas abaixo"))] + list(energy_choices)


def _energy_choices(request: HttpRequest, chart_id: UUID) -> list[tuple[str, str]]:
    """The energy expenditure of the latest finalized assessment of the chart, to copy the targets from."""
    service = AssessmentService()
    for header in service.assessments(actor=request.user, chart_id=chart_id):
        if header.status != "final":
            continue
        info = service.assessment(actor=request.user, assessment_id=header.sysid)
        if info.energy is None or info.energy.sysid is None:
            return []
        kcal = info.energy.target_kcal or info.energy.tee_kcal
        return [
            (
                str(info.energy.sysid),
                gettext("Da avaliação %(code)s (%(kcal)s kcal)") % {"code": header.code, "kcal": kcal},
            )
        ]
    return []


@never_cache
@tenant_page()
def plan_new(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    try:
        choices = _energy_choices(request, chart_id)
        templates = TemplateService().templates(actor=request.user)
    except NotFound:
        raise Http404 from None
    phase, phase_initial = _phase_initial(
        request, chart_id, request.POST.get("training_phase") or request.GET.get("phase")
    )
    form = PlanNewForm(request.POST or None, energy_choices=choices, initial=phase_initial)
    status = 200
    if request.method == "POST":
        status = 400
        template_id = request.POST.get("template_id") or None
        if form.is_valid():
            values = form.cleaned_data
            try:
                with transaction.atomic():
                    info = PlanService().draft(
                        actor=request.user,
                        chart_id=chart_id,
                        kind=values["kind"],
                        title=values["title"],
                        food_source=values["food_source"] or "",
                        energy_assessment_id=UUID(values["targets_from"]) if values["targets_from"] else None,
                        target_kcal=values["target_kcal"],
                        target_macros=tuple(
                            (name, values[name]) for name, _label in MACROS if values[name] is not None
                        ),
                        starts_on=values["starts_on"],
                        ends_on=values["ends_on"],
                        template_id=UUID(template_id) if template_id else None,
                        idempotency_key=uuid4().hex,
                        training_phase_id=values["training_phase"],
                    )
            except InvalidInput as error:
                for key, problems in error.errors.items():
                    for problem in problems:
                        form.add_error(key if key in form.fields else None, problem)
            except (NotFound, Forbidden, ValueError):
                raise Http404 from None
            else:
                return redirect("med_nutrition:plan_edit", organization_id, info.header.sysid)
    return render(
        request,
        "med_nutrition/plan_new.html",
        {
            "organization_id": organization_id,
            "chart_id": chart_id,
            "form": form,
            "templates": templates,
            "phase": phase,
        },
        status=status,
    )


def _phase_initial(request: HttpRequest, chart_id: UUID, wanted: str | None) -> tuple[Any, dict[str, Any]]:
    """The phase of a periodization of the chart (``?phase=``) and the targets it offers to the new plan: the energy
    typed in the phase (or that of its macronutrients) and the grams per day for the newest weight (#95)."""
    from .service_api import PeriodizationService

    if not wanted:
        return None, {}
    try:
        phase_id = UUID(str(wanted))
    except ValueError:
        return None, {}
    service = PeriodizationService()
    phase = next(
        (
            item
            for periodization in service.periodizations(actor=request.user, chart_id=chart_id)
            for item in periodization.phases
            if item.sysid == phase_id
        ),
        None,
    )
    if phase is None:
        return None, {}
    initial: dict[str, Any] = {
        "training_phase": phase.sysid,
        "title": phase.label,
        "starts_on": phase.starts_on,
        "ends_on": phase.ends_on,
    }
    targets = service.phase_targets(actor=request.user, phase_id=phase.sysid, chart_id=chart_id)
    if targets is not None:
        initial.update(dict(targets.macros))
        initial["target_kcal"] = targets.target_kcal or targets.macro_kcal or None
    elif phase.target_kcal:
        initial["target_kcal"] = phase.target_kcal
    return {"info": phase, "targets": targets}, initial


# ---------------------------------------------------------------------------------------------- editor


class ItemForm(forms.Form):
    food_ref = forms.CharField(widget=forms.HiddenInput, max_length=40)
    meal_id = forms.UUIDField(widget=forms.HiddenInput)
    quantity = forms.DecimalField(
        label=_("Quantidade"), min_value=Decimal("0.001"), max_value=Decimal(5000), decimal_places=3, localize=True
    )
    measure = forms.ChoiceField(label=_("Medida"), required=False)
    note = forms.CharField(label=_("Observação"), required=False, max_length=200)

    def __init__(self, *args, measures=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["measure"].choices = [("", gettext("Gramas"))] + [
            ("serving" if item.sysid is None else str(item.sysid), f"{item.label} ({item.grams.normalize()} g)")
            for item in measures
        ]


def _save_quantities(request: HttpRequest, info: Any) -> Any:
    """The quantities typed in the editor's table ("Recalcular"): one update per item that changed."""
    service = PlanService()
    revision = _revision(request)
    for meal in info.meals:
        for item in meal.items:
            typed = request.POST.get(f"quantity_{item.sysid}")
            if typed is None:
                continue
            value = _decimal(typed)
            if value is None:
                raise InvalidInput({"quantity": [gettext("Use números nas quantidades.")]})
            if value == item.quantity:
                continue
            info = service.update_item(
                actor=request.user,
                plan_id=info.header.sysid,
                item_id=item.sysid,
                data=PlanItemInput(item.food_ref, value, item.measure_key, item.note),
                expected_revision=revision,
            )
            revision = info.header.revision
    return info


@never_cache
@tenant_page()
def plan_edit(request: HttpRequest, organization_id: UUID, plan_id: UUID) -> HttpResponse:
    service = PlanService()
    info = _plan(request, plan_id)
    if not info.writable:
        return redirect("med_nutrition:plan", organization_id, plan_id)
    action = request.POST.get("action", "")
    fragment = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    hits: tuple[Any, ...] = ()
    search_meal = ""
    item_form = None
    chosen = None
    revision = _revision(request)
    back = redirect("med_nutrition:plan_edit", organization_id, plan_id)
    try:
        with transaction.atomic():
            if action == "recalculate":
                info = _save_quantities(request, info)
                if fragment:
                    return render(
                        request,
                        "med_nutrition/_plan_totals.html",
                        {"organization_id": organization_id, "info": info, **_totals_context(request, info)},
                    )
                return back
            if action == "add_meal":
                service.add_meal(
                    actor=request.user,
                    plan_id=plan_id,
                    label=request.POST.get("label", ""),
                    time=request.POST.get("time", ""),
                    free_text=request.POST.get("free_text", ""),
                    expected_revision=revision,
                )
                return back
            if action in ("save_meal", "copy_meal", "remove_meal"):
                meal_id = UUID(request.POST.get("meal_id", ""))
                if action == "save_meal":
                    service.update_meal(
                        actor=request.user,
                        plan_id=plan_id,
                        meal_id=meal_id,
                        label=request.POST.get("label", ""),
                        time=request.POST.get("time", ""),
                        free_text=request.POST.get("free_text", ""),
                        expected_revision=revision,
                    )
                elif action == "copy_meal":
                    service.copy_meal(actor=request.user, plan_id=plan_id, meal_id=meal_id, expected_revision=revision)
                else:
                    service.remove_meal(
                        actor=request.user, plan_id=plan_id, meal_id=meal_id, expected_revision=revision
                    )
                return back
            if action in ("up", "down", "remove_item"):
                item_id = UUID(request.POST.get("item_id", ""))
                if action == "remove_item":
                    service.remove_item(
                        actor=request.user, plan_id=plan_id, item_id=item_id, expected_revision=revision
                    )
                else:
                    service.move_item(
                        actor=request.user,
                        plan_id=plan_id,
                        item_id=item_id,
                        direction=action,
                        expected_revision=revision,
                    )
                return back
            if action == "move_to":
                service.move_item(
                    actor=request.user,
                    plan_id=plan_id,
                    item_id=UUID(request.POST.get("item_id", "")),
                    meal_id=UUID(request.POST.get("meal_id", "")),
                    expected_revision=revision,
                )
                return back
            if action == "targets":
                service.set_targets(
                    actor=request.user,
                    plan_id=plan_id,
                    target_kcal=int(request.POST["target_kcal"]) if request.POST.get("target_kcal") else None,
                    target_macros=tuple(
                        (name, int(request.POST[name])) for name, _label in MACROS if request.POST.get(name)
                    ),
                    expected_revision=revision,
                )
                return back
            if action == "details":
                from datetime import date

                def day(name: str) -> date | None:
                    value = request.POST.get(name, "")
                    return date.fromisoformat(value) if value else None

                service.set_details(
                    actor=request.user,
                    plan_id=plan_id,
                    title=request.POST.get("title", ""),
                    starts_on=day("starts_on"),
                    ends_on=day("ends_on"),
                    internal_note=request.POST.get("internal_note", ""),
                    patient_guidance=request.POST.get("patient_guidance", ""),
                    expected_revision=revision,
                )
                return back
            if action == "search":
                search_meal = request.POST.get("meal_id", "")
                term = request.POST.get("term", "").strip()
                if not 2 <= len(term) <= 100:
                    messages.error(request, gettext("Busque com ao menos 2 letras."))
                else:
                    sources = (info.food_source_code,) if info.food_source_code else None
                    hits = FoodService().search(actor=request.user, query=term, sources=sources, limit=20)
                    if not hits:
                        messages.error(request, gettext("Nenhum alimento encontrado."))
            elif action in ("choose", "add_item"):
                ref = request.POST.get("food_ref", "")
                measures = FoodService().measures(actor=request.user, ref=ref)
                (chosen,) = FoodService().food_vectors(actor=request.user, refs=(ref,))
                item_form = ItemForm(
                    request.POST if action == "add_item" else None,
                    measures=measures,
                    initial={"food_ref": ref, "meal_id": request.POST.get("meal_id", "")},
                )
                if action == "add_item" and item_form.is_valid():
                    values = item_form.cleaned_data
                    try:
                        with transaction.atomic():
                            service.add_item(
                                actor=request.user,
                                plan_id=plan_id,
                                meal_id=values["meal_id"],
                                data=PlanItemInput(
                                    values["food_ref"], values["quantity"], values["measure"], values["note"]
                                ),
                                expected_revision=revision,
                            )
                    except InvalidInput as error:
                        for key, problems in error.errors.items():
                            for problem in problems:
                                item_form.add_error(key if key in item_form.fields else None, problem)
                    else:
                        return back
    except InvalidInput as error:
        _errors(request, error)
        return back
    except (ValueError, KeyError):
        messages.error(request, gettext("Confira os dados informados."))
        return back
    except Conflict as error:
        messages.error(request, str(error) or gettext("O plano mudou enquanto você editava. Confira e repita."))
        return back
    except (NotFound, Forbidden):
        raise Http404 from None
    info = _plan(request, plan_id)
    alerts = PlanService().alerts(actor=request.user, plan_id=plan_id)
    return render(
        request,
        "med_nutrition/plan_edit.html",
        {
            "organization_id": organization_id,
            "info": info,
            "alerts": alerts,
            "alert_items": {alert.item_id for alert in alerts},
            "hits": hits,
            "search_meal": search_meal,
            "item_form": item_form,
            "item_meal": request.POST.get("meal_id", "") if item_form is not None else "",
            "chosen": chosen,
            "macros": MACROS,
            "targets": dict(info.target_macros),
            **_totals_context(request, info),
        },
        status=400 if item_form is not None and item_form.is_bound and item_form.errors else 200,
    )


# ---------------------------------------------------------------------------------------------- substitutes


@never_cache
@tenant_page()
def plan_substitutes(request: HttpRequest, organization_id: UUID, plan_id: UUID, item_id: UUID) -> HttpResponse:
    service = PlanService()
    info = _plan(request, plan_id)
    item = next((item for meal in info.meals for item in meal.items if item.sysid == item_id), None)
    if item is None:
        raise Http404
    if not info.writable:
        return redirect("med_nutrition:plan", organization_id, plan_id)
    action = request.POST.get("action", "")
    basis = request.POST.get("basis", "group") if request.method == "POST" else "group"
    query = request.POST.get("query", "")
    back = redirect("med_nutrition:plan_substitutes", organization_id, plan_id, item_id)
    options: tuple[Any, ...] = ()
    try:
        if action == "add":
            with transaction.atomic():
                service.add_substitute(
                    actor=request.user,
                    plan_id=plan_id,
                    item_id=item_id,
                    data=PlanItemInput(
                        request.POST.get("food_ref", ""),
                        _decimal(request.POST.get("quantity", "")) or Decimal(0),
                        request.POST.get("measure", ""),
                    ),
                    basis=basis,
                    expected_revision=_revision(request),
                )
            messages.success(request, gettext("Substituto incluído."))
            return back
        if action == "remove":
            with transaction.atomic():
                service.remove_substitute(
                    actor=request.user,
                    plan_id=plan_id,
                    substitute_id=UUID(request.POST.get("substitute_id", "")),
                    expected_revision=_revision(request),
                )
            return back
        if basis == "group" or (action == "suggest" and query):
            options = service.suggest_substitutes(
                actor=request.user, plan_id=plan_id, item_id=item_id, basis=basis, query=query
            )
    except InvalidInput as error:
        _errors(request, error)
        if action in ("add", "remove"):
            return back
    except ValueError:
        return back
    except Conflict as error:
        messages.error(request, str(error) or gettext("O plano mudou enquanto você editava."))
        return back
    except (NotFound, Forbidden):
        raise Http404 from None
    return render(
        request,
        "med_nutrition/plan_substitutes.html",
        {
            "organization_id": organization_id,
            "info": info,
            "item": item,
            "options": options,
            "basis": basis,
            "query": query,
        },
    )


# ---------------------------------------------------------------------------------------------- food table


@never_cache
@tenant_page()
def plan_source(request: HttpRequest, organization_id: UUID, plan_id: UUID) -> HttpResponse:
    info = _plan(request, plan_id)
    if not info.writable:
        return redirect("med_nutrition:plan", organization_id, plan_id)
    report = None
    if request.method == "POST":
        confirm = request.POST.get("confirm") == "1"
        try:
            with transaction.atomic():
                report = PlanService().change_food_source(
                    actor=request.user,
                    plan_id=plan_id,
                    food_source=request.POST.get("food_source", ""),
                    confirm=confirm,
                    expected_revision=_revision(request),
                )
        except InvalidInput as error:
            _errors(request, error)
        except Conflict as error:
            messages.error(request, str(error) or gettext("O plano mudou enquanto você editava."))
            return redirect("med_nutrition:plan_edit", organization_id, plan_id)
        except (NotFound, Forbidden):
            raise Http404 from None
        else:
            if confirm:
                messages.success(request, gettext("Tabela do plano trocada."))
                return redirect("med_nutrition:plan_edit", organization_id, plan_id)
    return render(
        request,
        "med_nutrition/plan_source.html",
        {"organization_id": organization_id, "info": info, "report": report, "sources": SOURCES[1:]},
    )


# ---------------------------------------------------------------------------------------------- finalize, read


@never_cache
@tenant_page()
def plan_finalize(request: HttpRequest, organization_id: UUID, plan_id: UUID) -> HttpResponse:
    info = _plan(request, plan_id)
    if not info.writable:
        return redirect("med_nutrition:plan", organization_id, plan_id)
    alerts = PlanService().alerts(actor=request.user, plan_id=plan_id)
    if request.method == "POST":
        try:
            with transaction.atomic():
                PlanService().finalize(
                    actor=request.user,
                    plan_id=plan_id,
                    acknowledge_alerts=request.POST.get("acknowledge") == "1",
                    expected_revision=_revision(request),
                )
        except Conflict as error:
            messages.error(request, str(error))
            if error.code != "alerts":
                return redirect("med_nutrition:plan_edit", organization_id, plan_id)
        except (NotFound, Forbidden):
            raise Http404 from None
        else:
            messages.success(request, gettext("Plano finalizado."))
            return redirect("med_nutrition:plan", organization_id, plan_id)
    return render(
        request,
        "med_nutrition/plan_finalize.html",
        {
            "organization_id": organization_id,
            "info": info,
            "alerts": alerts,
            "serious": [alert for alert in alerts if alert.serious],
            **_totals_context(request, info),
        },
        status=400 if request.method == "POST" else 200,
    )


def _author_council(request: HttpRequest, info: Any) -> str:
    """The author's council for the printout: from the issued document, or from the author's own record."""
    if info.document_id is not None:
        from applications.med_records.service_api import RecordsService

        try:
            header = RecordsService().document(actor=request.user, document_id=info.document_id, printing=True).header
        except ServiceError:
            return ""
        return f"{header.author_name} · {header.author_council}"
    if info.header.author_id == request.user.pk:
        from applications.med_scheduling.service_api import SchedulingService

        professional = SchedulingService().my_professional(actor=request.user)
        if professional is not None and professional.council_label:
            return f"{professional.display_name} · {professional.council_label}"
    return ""


@never_cache
@tenant_page()
def plan_view(request: HttpRequest, organization_id: UUID, plan_id: UUID) -> HttpResponse:
    info = _plan(request, plan_id)
    printing = request.GET.get("print") == "1"
    context = {"organization_id": organization_id, "info": info, **_totals_context(request, info)}
    if printing:
        from applications.med_scheduling.service_api import SchedulingService

        try:
            context["practice"] = SchedulingService().practice(actor=request.user)
        except ServiceError:
            context["practice"] = None
        context["author_line"] = _author_council(request, info)
        return render(request, "med_nutrition/plan_print.html", context)
    return render(request, "med_nutrition/plan.html", context)


SHOPPING_DAYS = (1, 3, 7, 14, 15, 30)


@never_cache
@tenant_page()
def plan_shopping(request: HttpRequest, organization_id: UUID, plan_id: UUID) -> HttpResponse:
    """The shopping list of a final plan, for printing (RF-22): ``?days=`` is only a number of days."""
    try:
        days = int(request.GET.get("days", "7"))
    except ValueError:
        days = 7
    if days not in SHOPPING_DAYS:
        days = 7
    try:
        info = PlanService().shopping_list(actor=request.user, plan_id=plan_id, days=days)
    except NotFound:
        raise Http404 from None
    except Conflict as error:
        messages.error(request, str(error))
        return redirect("med_nutrition:plan", organization_id, plan_id)
    return render(
        request,
        "med_nutrition/plan_shopping.html",
        {"organization_id": organization_id, "info": info, "day_options": SHOPPING_DAYS},
    )


@never_cache
@require_POST
@tenant_page()
def plan_command(request: HttpRequest, organization_id: UUID, plan_id: UUID) -> HttpResponse:
    """The commands of a final plan: a new plan from it, archive, issue as a document, save as a template."""
    service = PlanService()
    action = request.POST.get("action", "")
    try:
        with transaction.atomic():
            if action == "copy":
                info = service.supersede(actor=request.user, plan_id=plan_id, idempotency_key=uuid4().hex)
                return redirect("med_nutrition:plan_edit", organization_id, info.header.sysid)
            if action == "archive":
                service.archive(actor=request.user, plan_id=plan_id, expected_revision=_revision(request))
                messages.success(request, gettext("Plano arquivado."))
            elif action == "issue":
                service.issue_document(actor=request.user, plan_id=plan_id)
                messages.success(request, gettext("Documento emitido no prontuário."))
            elif action == "template":
                TemplateService().create_from_plan(
                    actor=request.user,
                    plan_id=plan_id,
                    name=request.POST.get("name", ""),
                    tags=tuple(tag.strip() for tag in request.POST.get("tags", "").split(",") if tag.strip()),
                    personal=request.POST.get("personal") == "1",
                    idempotency_key=uuid4().hex,
                )
                messages.success(request, gettext("Modelo salvo."))
            else:
                raise Http404
    except InvalidInput as error:
        _errors(request, error)
    except Conflict as error:
        messages.error(request, str(error))
    except (NotFound, Forbidden):
        raise Http404 from None
    return redirect("med_nutrition:plan", organization_id, plan_id)


# ---------------------------------------------------------------------------------------------- templates


@never_cache
@tenant_page()
def templates_list(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    templates = TemplateService().templates(actor=request.user, include_inactive=True)
    return render(request, "med_nutrition/templates.html", {"organization_id": organization_id, "templates": templates})


class TemplateForm(forms.Form):
    name = forms.CharField(label=_("Nome"), max_length=120)
    tags = forms.CharField(label=_("Etiquetas"), required=False, max_length=400, help_text=_("Separadas por vírgula."))
    is_active = forms.BooleanField(label=_("Ativo"), required=False)


@never_cache
@tenant_page()
def template_edit(request: HttpRequest, organization_id: UUID, template_id: UUID) -> HttpResponse:
    found = next(
        (
            item
            for item in TemplateService().templates(actor=request.user, include_inactive=True)
            if item.sysid == template_id
        ),
        None,
    )
    if found is None:
        raise Http404
    form = TemplateForm(
        request.POST or None, initial={"name": found.name, "tags": ", ".join(found.tags), "is_active": found.is_active}
    )
    if request.method == "POST" and form.is_valid():
        values = form.cleaned_data
        try:
            with transaction.atomic():
                TemplateService().update(
                    actor=request.user,
                    template_id=template_id,
                    name=values["name"],
                    tags=tuple(tag.strip() for tag in values["tags"].split(",") if tag.strip()),
                    is_active=values["is_active"],
                    expected_revision=_revision(request),
                )
        except InvalidInput as error:
            for key, problems in error.errors.items():
                for problem in problems:
                    form.add_error(key if key in form.fields else None, problem)
        except Conflict:
            messages.error(request, gettext("O modelo mudou enquanto você editava."))
        except (NotFound, Forbidden):
            raise Http404 from None
        else:
            messages.success(request, gettext("Modelo salvo."))
            return redirect("med_nutrition:templates", organization_id)
    return render(
        request,
        "med_nutrition/template_edit.html",
        {"organization_id": organization_id, "template": found, "form": form},
        status=400 if request.method == "POST" else 200,
    )
