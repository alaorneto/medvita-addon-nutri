"""Pages of the meal plan (#34 to #38, #105): every read and write goes through ``PlanService``/``TemplateService``.

The editor works without JavaScript: each action is a POST with CSRF that redirects back, the food
search is a POST (the term never reaches the URL) and "Atualizar total" saves the quantities typed.
With ``static/med_nutrition/med_nutrition.js`` the same POST, sent with ``X-Requested-With``,
answers only the values that change, which the script swaps in. Clinical pages answer ``no-store`` and
never carry the patient's name in the title or the URL.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID, uuid4

from django import forms
from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils.translation import gettext, ngettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from applications.med_foods.service_api import FoodService, nutrients, round_output, source_label
from applications.med_patients.service_api import clinic_page, clinic_today
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound, ServiceError
from skeleton.web.confirm import Confirmation, confirmation_step
from skeleton.web.undo import undo_message

from . import comparison
from .calc import dri
from .clinical_page import author, chart_writable, frame, practice
from .plan_forms import (
    START_BLANK,
    START_LAST,
    START_TEMPLATE,
    TARGETS_LAST,
    TARGETS_TYPED,
    DeliverForm,
    DetailsForm,
    PlanItemForm,
    PlanNewForm,
    SearchForm,
    TargetsForm,
    TemplateSaveForm,
    apply_errors,
    current_sources,
)
from .plans import amount_text
from .quick_food import QuickFoodForm
from .service_api import AssessmentService, PeriodizationService, PlanItemInput, PlanService, TemplateService
from .situation import phases, plan_states
from .survey_views import MEALS

HEADLINE = ("energy_kcal", "protein_g", "carbohydrate_g", "lipid_g", "fiber_g")
# Finalized plans, whatever became of them since.
SEALED = ("final", "published", "archived")


def _plan(request: HttpRequest, plan_id: UUID) -> Any:
    try:
        return PlanService().plan(actor=request.user, plan_id=plan_id)
    except NotFound:
        raise Http404 from None


def _revision(request: HttpRequest) -> int:
    value = request.POST.get("revision", "")
    return int(value) if value.isdigit() else 0


def _uuid(value: object) -> UUID | None:
    try:
        return UUID(str(value))
    except ValueError:
        return None


def _decimal(value: str) -> Decimal | None:
    try:
        number = Decimal(str(value).strip().replace(".", "").replace(",", ".") if "," in str(value) else str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _day(value: Any) -> str:
    from .assessment_views import _date

    return _date(value)


def _kcal(value: Decimal | None) -> str:
    return comparison.quantity(round_output("energy_kcal", value), "kcal") if value is not None else "—"


def _errors(request: HttpRequest, error: InvalidInput) -> None:
    for problems in error.errors.values():
        for problem in problems:
            messages.error(request, problem)


def _title(info: Any) -> str:
    if info.header.title:
        return gettext("Plano alimentar: %(title)s") % {"title": info.header.title}
    return gettext("Plano alimentar")


def _frame(request: HttpRequest, organization_id: UUID, info: Any, *, title: str = "") -> dict[str, Any]:
    """The frame of a plan's page; with ``title``, of a step inside it, with the way back to the plan."""
    here = "plan_edit" if info.writable else "plan"
    parents = ()
    if title:
        parents = (
            (
                gettext("Plano %(code)s") % {"code": info.header.code},
                reverse(f"med_nutrition:{here}", args=(organization_id, info.header.sysid)),
            ),
        )
    return {
        **frame(
            request,
            organization_id,
            patient_id=info.header.patient_id,
            chart_id=info.header.chart_id,
            title=title or _title(info),
            parents=parents,
        ),
        "info": info,
        "page_title": title or _title(info),
        "plan_url": reverse(f"med_nutrition:{here}", args=(organization_id, info.header.sysid)),
        "section_url": reverse("med_nutrition:patient_section", args=(organization_id, info.header.patient_id)),
    }


# ---------------------------------------------------------------------------------------------- what a plan shows


def _alert_code(alert: Any) -> str:
    if alert.kind == "allergy":
        return "allergy_serious" if alert.serious else "allergy"
    return alert.kind


def _alert_notice(alerts: tuple[Any, ...]) -> list[dict[str, Any]]:
    """One sentence for each kind of alert, with the foods and their meals: "1 alimento tem alergia registrada…"."""
    groups: dict[str, list[Any]] = {}
    for alert in alerts:
        groups.setdefault(alert.kind, []).append(alert)
    texts: dict[str, Callable[[int], str]] = {
        "allergy": lambda count: ngettext(
            "%(count)s alimento tem alergia registrada", "%(count)s alimentos têm alergia registrada", count
        ),
        "intolerance": lambda count: ngettext(
            "%(count)s alimento tem intolerância registrada", "%(count)s alimentos têm intolerância registrada", count
        ),
        "restriction": lambda count: ngettext(
            "%(count)s alimento não cabe na restrição do paciente",
            "%(count)s alimentos não cabem na restrição do paciente",
            count,
        ),
    }
    rows = []
    for kind, found in groups.items():
        foods = {alert.item_id: f"{alert.food_name} ({alert.meal_label})" for alert in found}
        rows.append(
            {
                "text": texts[kind](len(foods)) % {"count": len(foods)},
                "foods": "; ".join(foods.values()),
                "serious": any(alert.serious for alert in found),
            }
        )
    return rows


def _meal_rows(info: Any, alerts: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    by_item: dict[UUID, str] = {}
    for alert in alerts:  # the serious ones come first
        by_item.setdefault(alert.item_id, _alert_code(alert))
    rows = []
    for meal in info.meals:
        energies = [item.energy_kcal for item in meal.items if item.energy_kcal is not None]
        items = [
            {
                "item": item,
                "amount": amount_text(item.quantity, item.measure_label, item.grams),
                "unit": f"{item.measure_label} ({comparison.quantity(item.grams.quantize(Decimal('0.1')), 'g')})"
                if item.measure_label
                else "g",
                "energy": _kcal(item.energy_kcal),
                "source": source_label(item.source_code, item.source_version)
                if item.source_code == "custom" or not info.food_source_code
                else "",
                "options": [
                    f"{sub.food_name}, {amount_text(sub.quantity, sub.measure_label, sub.grams)}"
                    for sub in item.substitutes
                ],
                "alert": by_item.get(item.sysid, ""),
            }
            for item in meal.items
        ]
        title = f"{meal.label} · {meal.time}" if meal.time else meal.label
        rows.append(
            {
                "meal": meal,
                "title": title,
                "energy": _kcal(sum(energies, Decimal(0))) if energies else "",
                "items": items,
                "alerts": any(item["alert"] for item in items),
                "others": [other for other in info.meals if other.sysid != meal.sysid],
            }
        )
    return rows


def _totals_context(request: HttpRequest, info: Any) -> dict[str, Any]:
    """The day against the targets and the reference, in the words of the page; nothing for a free plan."""
    if info.header.kind != "calculated":
        return {"day_rows": [], "reference_rows": [], "summary": ""}
    totals = PlanService().totals(actor=request.user, plan_id=info.header.sysid)
    described = {item.code: item for item in nutrients()}
    day, percent = dict(totals.day), dict(totals.target_percent)
    targets = {"energy_kcal": info.target_kcal, **dict(info.target_macros)}
    rows = []
    for code in HEADLINE:
        value, unit = day.get(code), described[code].unit
        text = comparison.quantity(round_output(code, value), unit) if value is not None else "—"
        if value is not None and targets.get(code):
            text = gettext("%(value)s de %(target)s · %(percent)s") % {
                "value": comparison.number(round_output(code, value)),
                "target": comparison.quantity(targets[code], unit),
                "percent": comparison.quantity(percent[code].quantize(Decimal(1)), "%") if code in percent else "—",
            }
        rows.append({"label": described[code].label, "text": text, "incomplete": code in totals.incomplete})
    references = []
    for item in totals.dri:
        if item.status not in dri.DEFICITS | dri.EXCESSES or item.nutrient not in described:
            continue
        nutrient = described[item.nutrient]
        limit = item.ul if item.ul is not None else item.cdrr
        recommended = item.rda if item.rda is not None else item.ai
        above = item.status in dri.EXCESSES
        references.append(
            {
                "label": f"{nutrient.label}, {comparison.quantity(item.intake, nutrient.unit)}",
                "against": (gettext("Limite: %(value)s") if above else gettext("Recomendado: %(value)s"))
                % {"value": comparison.quantity(limit if above else recommended, nutrient.unit)},
                "status": item.status,
            }
        )
    energy = day.get("energy_kcal")
    summary = _kcal(energy)
    if energy is not None and info.target_kcal:
        summary = gettext("%(value)s de %(target)s, %(percent)s da meta") % {
            "value": comparison.number(round_output("energy_kcal", energy)),
            "target": comparison.quantity(info.target_kcal, "kcal"),
            "percent": comparison.quantity(percent["energy_kcal"].quantize(Decimal(1)), "%"),
        }
    return {"day_rows": rows, "reference_rows": references, "summary": summary if energy is not None else ""}


# ---------------------------------------------------------------------------------------------- new plan


def _starts(plans: Any, templates: Any) -> list[tuple[str, Any, Any]]:
    last = next((item for item in plans if item.status in SEALED), None)
    options: list[tuple[str, Any, Any]] = []
    if last is not None:
        name = f"{last.code}, {last.title}" if last.title else last.code
        options.append(
            (
                START_LAST,
                gettext("Último plano"),
                gettext("%(plan)s, de %(day)s. Traz as refeições e os alimentos; metas e datas são novas.")
                % {"plan": name, "day": _day(last.starts_on or last.created_at)},
            )
        )
    if templates:
        options.append(
            (START_TEMPLATE, gettext("Um modelo"), gettext("Traz as refeições e os alimentos do modelo escolhido."))
        )
    options.append((START_BLANK, gettext("Em branco"), gettext("Você monta as refeições uma a uma.")))
    return options


def _phase_option(request: HttpRequest, chart_id: UUID, phase: Any) -> tuple[tuple[str, Any, Any], dict[str, Any]]:
    """The targets a phase offers: its energy (or that of its macronutrients) and the grams for the newest weight."""
    found = PeriodizationService().phase_targets(actor=request.user, phase_id=phase.sysid, chart_id=chart_id)
    kcal = (found.target_kcal or found.macro_kcal) if found is not None else phase.target_kcal
    macros = tuple(found.macros) if found is not None else ()
    title = gettext("Da fase %(name)s, até %(day)s") % {"name": phase.label, "day": _day(phase.ends_on)}
    if kcal:
        title = gettext("Da fase %(name)s: %(kcal)s, até %(day)s") % {
            "name": phase.label,
            "kcal": comparison.quantity(kcal, "kcal"),
            "day": _day(phase.ends_on),
        }
    text = ""
    if macros:
        words = {
            "protein_g": gettext("proteína"),
            "carbohydrate_g": gettext("carboidrato"),
            "lipid_g": gettext("lipídio"),
        }
        text = gettext("%(macros)s, do g/kg da fase com o peso de %(weight)s. Confira no plano.") % {
            "macros": ", ".join(f"{words[name]} {comparison.quantity(value, 'g')}" for name, value in macros),
            "weight": comparison.quantity(found.weight_kg, "kg"),
        }
    elif any((phase.protein_g_per_kg, phase.carbohydrate_g_per_kg, phase.lipid_g_per_kg)):
        text = gettext("Só a energia: sem avaliação finalizada com peso, os gramas não saem do g/kg.")
    return (f"phase:{phase.sysid}", title, text), {"target_kcal": kcal or None, "macros": macros}


def _new_plan_choices(
    request: HttpRequest, organization_id: UUID, chart_id: UUID, wanted: str | None
) -> dict[str, Any]:
    """Everything the form offers, read once: where to start from, the targets known and the tables in use."""
    actor, today = request.user, clinic_today(actor=request.user)
    plans = PlanService().plans(actor=actor, chart_id=chart_id)
    templates = TemplateService().templates(actor=actor)
    states = plan_states(plans, today)
    current = next((item for item in plans if states[item.sysid] == "current"), None)
    last = current or next((item for item in plans if item.status in SEALED), None)
    ordered = [last, *(item for item in plans if item is not last)] if last is not None else list(plans)

    assessments = AssessmentService().assessments(actor=actor, chart_id=chart_id)
    targets: list[tuple[str, Any, Any]] = []
    for header in assessments:
        if header.status != "final":
            continue
        energy = AssessmentService().assessment(actor=actor, assessment_id=header.sysid).energy
        if energy is not None and energy.sysid is not None:
            kcal = energy.target_kcal or energy.tee_kcal
            targets.append(
                (
                    f"energy:{energy.sysid}",
                    gettext("Da avaliação de %(day)s: %(kcal)s")
                    % {"day": _day(header.assessed_at), "kcal": comparison.quantity(kcal, "kcal")},
                    "",
                )
            )
        break
    draft = next((item for item in assessments if item.status == "draft" and item.author_id == actor.pk), None)

    cycles = PeriodizationService().periodizations(actor=actor, chart_id=chart_id)
    here, following = phases(cycles, today)
    offered = [item for item in (here, following) if item is not None]
    asked = None
    if wanted:
        asked = next((phase for cycle in cycles for phase in cycle.phases if str(phase.sysid) == wanted), None)
        if asked is not None and asked.sysid not in {item.sysid for item in offered}:
            offered.append(asked)
    phase_values = {}
    for phase in offered:
        option, values = _phase_option(request, chart_id, phase)
        if values["target_kcal"] or values["macros"]:
            targets.append(option)
            phase_values[option[0]] = {**values, "phase": phase}
    if last is not None and last.target_kcal:
        targets.append(
            (
                TARGETS_LAST,
                gettext("Do plano %(code)s: %(kcal)s")
                % {"code": last.code, "kcal": comparison.quantity(last.target_kcal, "kcal")},
                "",
            )
        )
    targets.append((TARGETS_TYPED, gettext("Digitar as metas"), gettext("Pode ficar em branco e entrar depois.")))

    sources = current_sources(actor)
    source_help, source = "", sources[0][0] if sources else ""
    if last is not None and last.kind == "calculated":
        detail = PlanService().plan(actor=actor, plan_id=last.sysid)
        used = source_label(detail.food_source_code, detail.food_source_version) if detail.food_source_code else ""
        if used:
            source_help = gettext("O último plano usa a %(table)s.") % {"table": used}
            if detail.food_source_code in dict(sources):
                source = detail.food_source_code

    initial: dict[str, Any] = {
        "start": START_LAST if last is not None else START_BLANK,
        "starts_on": today,
        "targets_from": targets[0][0],
        "food_source": source,
    }
    if asked is not None:
        initial.update(
            training_phase=asked.sysid,
            title=asked.label,
            starts_on=max(today, asked.starts_on),
            ends_on=asked.ends_on,
        )
        if f"phase:{asked.sysid}" in phase_values:
            initial["targets_from"] = f"phase:{asked.sysid}"
    return {
        "last": last,
        "phases": phase_values,
        "draft_url": reverse("med_nutrition:assessment_edit", args=(organization_id, draft.sysid)) if draft else "",
        "initial": initial,
        "form": {
            "starts": _starts(ordered, templates),
            "templates": [
                (
                    str(item.sysid),
                    ngettext("%(name)s · %(count)s refeição", "%(name)s · %(count)s refeições", item.meal_count)
                    % {"name": item.name, "count": item.meal_count}
                    + " · "
                    + (gettext("pessoal") if item.personal else gettext("da clínica")),
                )
                for item in templates
            ],
            "targets": targets,
            "sources": sources,
            "source_help": source_help,
        },
        "kinds": {str(item.sysid): (item.kind, item.food_source_code) for item in templates},
    }


def _draft_from(request: HttpRequest, chart_id: UUID, form: PlanNewForm, choices: dict[str, Any]) -> Any:
    values, last = form.cleaned_data, choices["last"]
    source = values["targets_from"]
    data: dict[str, Any] = {
        "kind": values.get("kind") or "calculated",
        "food_source": values["food_source"],
        "training_phase_id": values["training_phase"],
    }
    if values["start"] == START_LAST:
        data.update(from_plan_id=last.sysid, kind=last.kind, food_source="")
    elif values["start"] == START_TEMPLATE:
        data.update(template_id=UUID(values["template_id"]), kind=choices["kinds"][values["template_id"]][0])
    if source == TARGETS_TYPED:
        data.update(target_kcal=values["target_kcal"], target_macros=form.macros())
    elif source == TARGETS_LAST:
        detail = PlanService().plan(actor=request.user, plan_id=last.sysid)
        data.update(target_kcal=detail.target_kcal, target_macros=detail.target_macros)
    elif source in choices["phases"]:
        offered = choices["phases"][source]
        data.update(
            target_kcal=offered["target_kcal"],
            target_macros=tuple((name, int(value)) for name, value in offered["macros"]),
            training_phase_id=data["training_phase_id"] or offered["phase"].sysid,
        )
    else:
        data["energy_assessment_id"] = UUID(source.partition(":")[2])
    return PlanService().draft(
        actor=request.user,
        chart_id=chart_id,
        title=values["title"],
        starts_on=values["starts_on"],
        ends_on=values["ends_on"],
        idempotency_key=uuid4().hex,
        **data,
    )


@never_cache
@require_GET
@clinic_page()
def chart_plan_new(request: HttpRequest, organization_id: UUID, patient_id: UUID, chart_id: UUID) -> HttpResponse:
    """The "Novo plano alimentar" of the chart's header, whose address carries the patient too."""
    try:
        writable, owner = chart_writable(request, chart_id)
    except NotFound:
        raise Http404 from None
    if not writable or owner != patient_id:
        raise Http404
    return redirect("med_nutrition:plan_new", organization_id, chart_id)


@never_cache
@clinic_page()
def plan_new(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """Where to start from, the targets and the dates; the plan opens ready to edit. ``?phase=`` is only a sysid."""
    try:
        writable, patient_id = chart_writable(request, chart_id)
        if not writable:
            raise Http404
        choices = _new_plan_choices(
            request, organization_id, chart_id, request.POST.get("training_phase") or request.GET.get("phase")
        )
    except NotFound:
        raise Http404 from None
    form = PlanNewForm(request.POST or None, initial=choices["initial"], **choices["form"])
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    info = _draft_from(request, chart_id, form, choices)
            except InvalidInput as error:
                apply_errors(form, error.errors)
            except Conflict as error:
                form.add_error(None, str(error))
            except (NotFound, Forbidden, ValueError):
                raise Http404 from None
            else:
                return redirect("med_nutrition:plan_edit", organization_id, info.header.sysid)
    return render(
        request,
        "med_nutrition/plan_new.html",
        {
            **frame(
                request,
                organization_id,
                patient_id=patient_id,
                chart_id=chart_id,
                title=gettext("Novo plano alimentar"),
            ),
            "form": form,
            "draft_url": choices["draft_url"],
            "section_url": reverse("med_nutrition:patient_section", args=(organization_id, patient_id)),
        },
        status=status,
    )


# ---------------------------------------------------------------------------------------------- editor


def _save_quantities(request: HttpRequest, info: Any) -> Any:
    """The quantities typed in the tables: one update per item that changed."""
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


def _meal_values(request: HttpRequest) -> dict[str, str]:
    return {name: request.POST.get(name, "") for name in ("label", "time", "free_text")}


class _Editor:
    """One request of the plan's draft: the forms of the page and what each action does to the plan.

    An action returns the message of what it did (the page goes back to itself) or ``None`` to show the page
    again with what was found or what is wrong."""

    def __init__(self, request: HttpRequest, info: Any) -> None:
        self.request, self.info, self.service = request, info, PlanService()
        self.plan = {"actor": request.user, "plan_id": info.header.sysid, "expected_revision": _revision(request)}
        action = request.POST.get("action", "")
        self.action = next((name for name in ("choose", "move_to") if name in request.POST), action)
        self.targets = TargetsForm(
            request.POST if self.action == "targets" else None,
            initial={"target_kcal": info.target_kcal, **dict(info.target_macros)},
        )
        self.details = DetailsForm(
            request.POST if self.action == "details" else None,
            initial={
                "title": info.header.title,
                "starts_on": info.header.starts_on,
                "ends_on": info.header.ends_on,
                "patient_guidance": info.patient_guidance,
                "internal_note": info.internal_note,
            },
        )
        self.search = SearchForm(request.POST if self.action == "search" else None)
        # The meal that receives a food (or is being renamed): from the link, or from the form of the step before.
        self.adding = _uuid(request.POST.get("meal_id") or request.POST.get("meal") or request.GET.get("add"))
        if self.action not in ("", "search", "choose", "add_item", "register"):
            self.adding = None
        self.renaming = _uuid(request.GET.get("meal"))
        self.hits: tuple[Any, ...] = ()
        self.item_form = self.quick_food = self.chosen = None

    def run(self) -> str | None:
        handler = getattr(self, f"do_{self.action}", None)
        if handler is None:
            raise InvalidInput({"action": [gettext("Escolha uma ação da página.")]})
        return handler()

    @property
    def meal(self) -> UUID:
        return UUID(self.request.POST.get("meal_id", ""))

    @property
    def item(self) -> UUID:
        return UUID(self.request.POST.get("item_id", ""))

    # -- meals
    def do_add_meal(self) -> str:
        self.service.add_meal(**self.plan, **_meal_values(self.request))
        return gettext("Refeição incluída.")

    def do_save_meal(self) -> str:
        self.service.update_meal(**self.plan, meal_id=self.meal, **_meal_values(self.request))
        return gettext("Refeição salva.")

    def do_copy_meal(self) -> str:
        self.service.copy_meal(**self.plan, meal_id=self.meal)
        return gettext("Refeição duplicada no fim do plano.")

    def do_remove_meal(self) -> str:
        self.service.remove_meal(**self.plan, meal_id=self.meal)
        return gettext("Refeição retirada.")

    # -- foods
    def do_recalculate(self) -> str:
        _save_quantities(self.request, self.info)
        return gettext("Quantidades salvas.")

    def do_up(self) -> str:
        self.service.move_item(**self.plan, item_id=self.item, direction="up")
        return ""

    def do_down(self) -> str:
        self.service.move_item(**self.plan, item_id=self.item, direction="down")
        return ""

    def do_move_to(self) -> str:
        self.service.move_item(**self.plan, item_id=self.item, meal_id=UUID(self.request.POST["move_to"]))
        return gettext("Alimento levado para a outra refeição.")

    def do_remove_item(self) -> str:
        self.service.remove_item(**self.plan, item_id=self.item)
        return gettext("Alimento retirado.")

    def do_search(self) -> None:
        if not self.search.is_valid():
            return
        term = self.search.cleaned_data["term"]
        sources = (self.info.food_source_code,) if self.info.food_source_code else None
        self.hits = FoodService().search(actor=self.request.user, query=term, sources=sources, limit=20)
        if not self.hits:
            self.quick_food = QuickFoodForm(initial={"new_name": term})

    def do_choose(self) -> None:
        self._open_item(self.request.POST["choose"])

    def _open_item(self, ref: str, data: Any = None) -> None:
        measures = FoodService().measures(actor=self.request.user, ref=ref)
        (self.chosen,) = FoodService().food_vectors(actor=self.request.user, refs=(ref,))
        self.item_form = PlanItemForm(data, measures=measures, initial={"food_ref": ref, "meal_id": self.adding})

    def do_add_item(self) -> str | None:
        self._open_item(self.request.POST.get("food_ref", ""), self.request.POST)
        if not self.item_form.is_valid():
            return None
        try:
            with transaction.atomic():
                self.service.add_item(
                    **self.plan, meal_id=self.item_form.cleaned_data["meal_id"], data=self.item_form.item()
                )
        except InvalidInput as error:
            apply_errors(self.item_form, error.errors)
            return None
        return gettext("Alimento incluído.")

    def do_register(self) -> str | None:
        """A food the library does not have, registered from the label and put in the meal at once."""
        self.quick_food = QuickFoodForm(self.request.POST)
        if not self.quick_food.is_valid() or self.adding is None:
            return None
        try:
            with transaction.atomic():
                food = self.quick_food.register(self.request.user)
                data = PlanItemInput(food.ref, self.quick_food.cleaned_data["new_servings"], "serving")
                self.service.add_item(**self.plan, meal_id=self.adding, data=data)
        except InvalidInput as error:
            self.quick_food.apply_errors(error.errors)
            return None
        except Forbidden:
            self.quick_food.add_error(None, gettext("Você não pode cadastrar alimentos na clínica."))
            return None
        return gettext("Alimento cadastrado e incluído.")

    # -- the plan
    def do_targets(self) -> str | None:
        if not self.targets.is_valid():
            return None
        self.service.set_targets(
            **self.plan, target_kcal=self.targets.cleaned_data["target_kcal"], target_macros=self.targets.macros()
        )
        return gettext("Metas salvas.")

    def do_details(self) -> str | None:
        if not self.details.is_valid():
            return None
        self.service.set_details(**self.plan, **self.details.cleaned_data)
        return gettext("Dados do plano salvos.")

    def bound(self) -> bool:
        """Whether the page shows again what the person typed, with what is wrong."""
        typed = (self.targets, self.details, self.search, self.item_form, self.quick_food)
        return any(form is not None and form.is_bound and form.errors for form in typed)


def _editor_context(request: HttpRequest, organization_id: UUID, info: Any, editor: _Editor | None) -> dict[str, Any]:
    alerts = PlanService().alerts(actor=request.user, plan_id=info.header.sysid)
    return {
        "organization_id": organization_id,
        "info": info,
        "alert_rows": _alert_notice(alerts),
        "meals": _meal_rows(info, alerts),
        "editor": editor,
        "food_table": source_label(info.food_source_code, info.food_source_version) if info.food_source_code else "",
        **_totals_context(request, info),
    }


@never_cache
@clinic_page()
def plan_edit(request: HttpRequest, organization_id: UUID, plan_id: UUID) -> HttpResponse:
    """The draft on one page. ``?add=`` opens the search of a meal and ``?meal=`` its name: both only a sysid."""
    info = _plan(request, plan_id)
    if not info.writable:
        return redirect("med_nutrition:plan", organization_id, plan_id)
    editor = _Editor(request, info)
    back = redirect("med_nutrition:plan_edit", organization_id, plan_id)
    live = request.headers.get("X-Requested-With") == "XMLHttpRequest" and editor.action == "recalculate"
    if request.method == "POST":
        try:
            with transaction.atomic():
                done = editor.run()
        except InvalidInput as error:
            _errors(request, error)
            return back
        except (ValueError, KeyError):
            messages.error(request, gettext("Confira os dados informados."))
            return back
        except Conflict as error:
            stale = gettext("O plano mudou enquanto você editava. Confira e repita.")
            messages.error(request, stale if error.code == "stale_revision" else str(error) or stale)
            return back
        except (NotFound, Forbidden):
            raise Http404 from None
        if done is not None:
            if live:
                fresh = _editor_context(request, organization_id, _plan(request, plan_id), None)
                return render(request, "med_nutrition/_plan_live.html", fresh)
            if done:
                messages.success(request, done)
            return back
    context = _editor_context(request, organization_id, info, editor)
    try:
        allergy_url = reverse("med_records:list_add", args=(organization_id, info.header.chart_id, "allergy"))
    except NoReverseMatch:
        allergy_url = ""
    return render(
        request,
        "med_nutrition/plan_edit.html",
        {
            **_frame(request, organization_id, info),
            **context,
            "hits": [
                {
                    "hit": hit,
                    "energy": _kcal(hit.energy_kcal),
                    "source": source_label(hit.source_code, hit.source_version),
                }
                for hit in editor.hits
            ],
            "allergy_url": allergy_url,
            "meal_names": MEALS,
        },
        status=400 if editor.bound() else 200,
    )


# ---------------------------------------------------------------------------------------------- swap and options


def _item(info: Any, item_id: UUID) -> tuple[Any, Any]:
    for meal in info.meals:
        for item in meal.items:
            if item.sysid == item_id:
                return meal, item
    raise Http404


def _option_rows(options: Any) -> list[dict[str, Any]]:
    rows = []
    for option in options:
        diff = option.diff_kcal.quantize(Decimal(1))
        rows.append(
            {
                "option": option,
                "amount": amount_text(option.quantity, option.measure_label, option.grams),
                "energy": _kcal(option.kcal),
                "difference": comparison.signed(diff, "kcal"),
            }
        )
    return rows


def _posted_item(request: HttpRequest) -> PlanItemInput:
    return PlanItemInput(
        request.POST.get("food_ref", ""),
        _decimal(request.POST.get("quantity", "")) or Decimal(0),
        request.POST.get("measure", ""),
    )


def _item_context(request: HttpRequest, organization_id: UUID, info: Any, meal: Any, item: Any, title: str) -> Any:
    where = f"{meal.label}, {meal.time}" if meal.time else meal.label
    alerts = [
        alert
        for alert in PlanService().alerts(actor=request.user, plan_id=info.header.sysid)
        if alert.item_id == item.sysid
    ]
    return {
        **_frame(request, organization_id, info, title=title),
        "item": item,
        "alert": _alert_code(alerts[0]) if alerts else "",
        "description": " · ".join(
            (where, amount_text(item.quantity, item.measure_label, item.grams), _kcal(item.energy_kcal))
        ),
    }


@never_cache
@clinic_page()
def plan_swap(request: HttpRequest, organization_id: UUID, plan_id: UUID, item_id: UUID) -> HttpResponse:
    """Another food in the place of one: suggestions with the same energy, or a search, and one button each."""
    service = PlanService()
    info = _plan(request, plan_id)
    if not info.writable:
        return redirect("med_nutrition:plan", organization_id, plan_id)
    meal, item = _item(info, item_id)
    here = reverse("med_nutrition:plan_swap", args=(organization_id, plan_id, item_id))
    search = SearchForm(request.POST if request.POST.get("action") == "search" else None)
    found = None
    status = 200
    try:
        if "food_ref" in request.POST:
            with transaction.atomic():
                fresh = service.replace_item(
                    actor=request.user,
                    plan_id=plan_id,
                    item_id=item_id,
                    data=_posted_item(request),
                    expected_revision=_revision(request),
                )
            placed = _item(fresh, item_id)[1]
            text = gettext("%(new)s no lugar de %(old)s.") % {"new": placed.food_name, "old": item.food_name}
            if item.substitutes:
                messages.success(request, text)
            else:  # going back would not bring the options of the old food, so only without them
                undo_message(
                    request,
                    text,
                    here,
                    fields={
                        "food_ref": item.food_ref,
                        "quantity": str(item.quantity).replace(".", ","),
                        "measure": item.measure_key,
                        "revision": fresh.header.revision,
                    },
                )
            return redirect("med_nutrition:plan_edit", organization_id, plan_id)
        if search.is_bound:
            if search.is_valid():
                found = service.substitute_search(
                    actor=request.user,
                    plan_id=plan_id,
                    item_id=item_id,
                    basis="kcal",
                    query=search.cleaned_data["term"],
                )
            else:
                status = 400
        suggested = service.substitute_search(actor=request.user, plan_id=plan_id, item_id=item_id)
    except InvalidInput as error:
        _errors(request, error)
        return redirect(here)
    except Conflict as error:
        stale = gettext("O plano mudou enquanto você editava. Confira e repita.")
        messages.error(request, stale if error.code == "stale_revision" else str(error))
        return redirect(here)
    except (NotFound, Forbidden):
        raise Http404 from None
    title = gettext("Trocar %(food)s") % {"food": item.food_name}
    return render(
        request,
        "med_nutrition/plan_swap.html",
        {
            **_item_context(request, organization_id, info, meal, item, title),
            "search": search,
            "found": _option_rows(found.options) if found is not None else None,
            "suggested": _option_rows(suggested.options),
            "hidden": suggested.hidden,
        },
        status=status,
    )


@never_cache
@clinic_page()
def plan_substitutes(request: HttpRequest, organization_id: UUID, plan_id: UUID, item_id: UUID) -> HttpResponse:
    """The options the patient may take instead of a food: the ones in the plan and more to include."""
    service = PlanService()
    info = _plan(request, plan_id)
    if not info.writable:
        return redirect("med_nutrition:plan", organization_id, plan_id)
    meal, item = _item(info, item_id)
    action = request.POST.get("action", "")
    here = redirect("med_nutrition:plan_substitutes", organization_id, plan_id, item_id)
    search = SearchForm(request.POST if action == "search" else None)
    basis = "kcal" if request.POST.get("basis") == "kcal" or search.is_bound else "group"
    found = None
    status = 200
    try:
        if action == "add":
            with transaction.atomic():
                service.add_substitute(
                    actor=request.user,
                    plan_id=plan_id,
                    item_id=item_id,
                    data=_posted_item(request),
                    basis=basis,
                    expected_revision=_revision(request),
                )
            messages.success(request, gettext("Opção incluída. O paciente vê no plano."))
            return here
        if action == "remove":
            with transaction.atomic():
                service.remove_substitute(
                    actor=request.user,
                    plan_id=plan_id,
                    substitute_id=UUID(request.POST.get("substitute_id", "")),
                    expected_revision=_revision(request),
                )
            messages.success(request, gettext("Opção retirada."))
            return here
        if not search.is_bound:
            found = service.substitute_search(actor=request.user, plan_id=plan_id, item_id=item_id)
        elif search.is_valid():
            found = service.substitute_search(
                actor=request.user, plan_id=plan_id, item_id=item_id, basis="kcal", query=search.cleaned_data["term"]
            )
        else:
            status = 400
    except InvalidInput as error:
        _errors(request, error)
        return here
    except ValueError:
        return here
    except Conflict as error:
        stale = gettext("O plano mudou enquanto você editava. Confira e repita.")
        messages.error(request, stale if error.code == "stale_revision" else str(error))
        return here
    except (NotFound, Forbidden):
        raise Http404 from None
    title = gettext("Opções de troca: %(food)s") % {"food": item.food_name}
    kept = {sub.food_ref for sub in item.substitutes}
    return render(
        request,
        "med_nutrition/plan_substitutes.html",
        {
            **_item_context(request, organization_id, info, meal, item, title),
            "search": search,
            "basis": basis,
            "chosen": [
                {
                    "sub": sub,
                    "amount": amount_text(sub.quantity, sub.measure_label, sub.grams),
                    "energy": _kcal(sub.energy_kcal),
                }
                for sub in item.substitutes
            ],
            "options": [
                row for row in _option_rows(found.options if found is not None else ()) if row["option"].ref not in kept
            ],
            "hidden": found.hidden if found is not None else 0,
        },
        status=status,
    )


# ---------------------------------------------------------------------------------------------- food table


class SourceForm(forms.Form):
    food_source = forms.ChoiceField()


@never_cache
@clinic_page()
def plan_source(request: HttpRequest, organization_id: UUID, plan_id: UUID) -> HttpResponse:
    """Two steps: choose the table, then read what changes before anything is written."""
    info = _plan(request, plan_id)
    if not info.writable:
        return redirect("med_nutrition:plan", organization_id, plan_id)
    try:
        sources = [item for item in current_sources(request.user) if item[0] != info.food_source_code]
    except NotFound:
        sources = []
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
            stale = gettext("O plano mudou enquanto você editava. Confira e repita.")
            messages.error(request, stale if error.code == "stale_revision" else str(error))
            return redirect("med_nutrition:plan_edit", organization_id, plan_id)
        except (NotFound, Forbidden):
            raise Http404 from None
        else:
            if confirm:
                messages.success(
                    request,
                    gettext("O plano agora usa a %(table)s.")
                    % {"table": source_label(report.food_source_code, report.food_source_version)},
                )
                return redirect("med_nutrition:plan_edit", organization_id, plan_id)
    foods = {item.sysid: item for meal in info.meals for item in meal.items}
    change = None
    if report is not None:
        before, after = report.kcal_before, report.kcal_after
        change = {
            "table": source_label(report.food_source_code, report.food_source_version),
            "before": _kcal(before),
            "after": _kcal(after),
            "difference": comparison.signed((after - before).quantize(Decimal(1)), "kcal")
            if before is not None and after is not None
            else "",
            "matched": [{"old": foods[row.item_id].food_name, "new": row.new_name} for row in report.matched],
            "unmatched": [foods[row.item_id].food_name for row in report.unmatched],
        }
    return render(
        request,
        "med_nutrition/plan_source.html",
        {
            **_frame(request, organization_id, info, title=gettext("Trocar a tabela do plano")),
            "report": report,
            "change": change,
            "sources": sources,
            "food_table": source_label(info.food_source_code, info.food_source_version)
            if info.food_source_code
            else gettext("todas as tabelas"),
            "steps": [
                {
                    "number": 1,
                    "label": gettext("Escolher tabela"),
                    "current": report is None,
                    "done": report is not None,
                },
                {"number": 2, "label": gettext("Conferir mudanças"), "current": report is not None, "done": False},
            ],
        },
        status=400 if request.method == "POST" and report is None else 200,
    )


# ---------------------------------------------------------------------------------------------- finalize


@never_cache
@clinic_page()
def plan_finalize(request: HttpRequest, organization_id: UUID, plan_id: UUID) -> HttpResponse:
    info = _plan(request, plan_id)
    if not info.writable:
        return redirect("med_nutrition:plan", organization_id, plan_id)
    alerts = PlanService().alerts(actor=request.user, plan_id=plan_id)
    serious = [alert for alert in alerts if alert.serious]
    status = 200
    if request.method == "POST":
        status = 400
        try:
            with transaction.atomic():
                PlanService().finalize(
                    actor=request.user,
                    plan_id=plan_id,
                    acknowledge_alerts=request.POST.get("acknowledge") == "1",
                    expected_revision=_revision(request),
                )
        except Conflict as error:
            if error.code != "alerts":
                stale = gettext("O plano mudou enquanto você editava. Confira e repita.")
                messages.error(request, stale if error.code == "stale_revision" else str(error))
                return redirect("med_nutrition:plan_edit", organization_id, plan_id)
        except (NotFound, Forbidden):
            raise Http404 from None
        else:
            messages.success(request, gettext("Plano finalizado. Falta entregar ao paciente."))
            return redirect("med_nutrition:plan", organization_id, plan_id)
    totals = _totals_context(request, info)
    use = PlanService().use(actor=request.user, plan_id=plan_id)
    foods = sum(len(meal.items) for meal in info.meals)
    checks = [
        {
            "label": gettext("Refeições"),
            "value": ngettext("%(meals)s, com %(foods)s alimento", "%(meals)s, com %(foods)s alimentos", foods)
            % {"meals": len(info.meals), "foods": foods}
            if info.header.kind == "calculated"
            else comparison.number(len(info.meals)),
        }
    ]
    if totals["summary"]:
        checks.insert(0, {"label": gettext("Energia"), "value": totals["summary"]})
    return render(
        request,
        "med_nutrition/plan_finalize.html",
        {
            **_frame(
                request, organization_id, info, title=gettext("Finalizar plano %(code)s") % {"code": info.header.code}
            ),
            "alert_rows": _alert_notice(alerts),
            "serious": bool(serious),
            "check_rows": checks,
            "consequences": _finalize_consequences(request, info, use, bool(serious)),
        },
        status=status,
    )


def _finalize_consequences(request: HttpRequest, info: Any, use: Any, serious: bool) -> list[str]:
    code = info.header.code
    lines = [gettext("O plano fica selado: para corrigir, você começa um plano novo a partir dele.")]
    if use.becomes == "current":
        lines.append(gettext("O %(code)s passa a Vigente hoje.") % {"code": code})
    elif use.becomes == "future" and info.header.starts_on:
        lines.append(gettext("O %(code)s começa em %(day)s.") % {"code": code, "day": _day(info.header.starts_on)})
    if use.leaving is not None:
        lines.append(gettext("O %(code)s passa a Substituído.") % {"code": use.leaving.code})
    if serious:
        lines.append(gettext("O alerta de alergia e a sua confirmação ficam registrados no plano."))
    return lines


# ---------------------------------------------------------------------------------------------- read, deliver, print


def _encounter_url(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> str:
    """The way back to the encounter the person has open in this chart, when there is one."""
    from applications.med_records.service_api import RecordsService

    try:
        recent = RecordsService().encounters(actor=request.user, chart_id=chart_id, page_size=10).items
        own = next((item for item in recent if not item.signed and item.author_id == request.user.pk), None)
        return reverse("med_records:encounter_edit", args=(organization_id, own.sysid)) if own else ""
    except (ServiceError, NoReverseMatch):
        return ""


def _delivery_text(info: Any) -> str:
    if info.header.delivered_at is None:
        return ""
    from django.utils import timezone
    from django.utils.formats import date_format

    moment = date_format(timezone.localtime(info.header.delivered_at), "SHORT_DATETIME_FORMAT")
    if info.header.delivered_via == "portal":
        return gettext("Entregue pelo portal em %(when)s.") % {"when": moment}
    return gettext("Entregue impresso em %(when)s.") % {"when": moment}


def _document_row(request: HttpRequest, organization_id: UUID, info: Any) -> dict[str, Any] | None:
    if info.document_id is None:
        return None
    from applications.med_records.service_api import RecordsService

    row = {
        "title": gettext("Documento do prontuário"),
        "url": reverse("med_records:document", args=(organization_id, info.document_id)),
    }
    try:
        headers = RecordsService().documents(actor=request.user, chart_id=info.header.chart_id)
    except ServiceError:
        return row
    header = next((item for item in headers if item.sysid == info.document_id), None)
    if header is not None:
        row["detail"] = gettext("%(code)s, emitido por %(author)s") % {
            "code": header.code,
            "author": header.author_name,
        }
        if header.replaced_by_code:
            row["detail"] += ". " + gettext("Substituído pelo %(code)s") % {"code": header.replaced_by_code}
    return row


@never_cache
@clinic_page()
def plan_view(request: HttpRequest, organization_id: UUID, plan_id: UUID) -> HttpResponse:
    info = _plan(request, plan_id)
    if request.GET.get("print") == "1":
        return _print_page(request, organization_id, info)
    use = PlanService().use(actor=request.user, plan_id=plan_id)
    writable = chart_writable(request, info.header.chart_id)[0]
    encounter_url = _encounter_url(request, organization_id, info.header.chart_id) if writable else ""
    alive = use.state in ("current", "future", "expired")
    return render(
        request,
        "med_nutrition/plan.html",
        {
            **_frame(request, organization_id, info),
            **_totals_context(request, info),
            "use": use,
            "meals": _meal_rows(info),
            "writable": writable,
            "alive": alive,
            "to_deliver": alive and writable and info.header.delivered_at is None,
            "delivery": _delivery_text(info),
            "document": _document_row(request, organization_id, info),
            "encounter_url": encounter_url,
            "author": author(request, info.header.author_id),
            "food_table": source_label(info.food_source_code, info.food_source_version)
            if info.food_source_code
            else "",
        },
    )


@never_cache
@clinic_page()
def plan_deliver(request: HttpRequest, organization_id: UUID, plan_id: UUID) -> HttpResponse:
    """How the patient receives the finalized plan; the consequence is said before the button."""
    info = _plan(request, plan_id)
    if not info.sealed or info.header.status == "archived" or not chart_writable(request, info.header.chart_id)[0]:
        return redirect("med_nutrition:plan", organization_id, plan_id)
    ask = "confirm_allergies" in request.POST
    is_author = info.header.author_id == request.user.pk
    form = DeliverForm(request.POST or None, ask_allergies=ask, author=is_author)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            channel = form.cleaned_data["channel"]
            try:
                with transaction.atomic():
                    PlanService().deliver(
                        actor=request.user,
                        plan_id=plan_id,
                        channel=channel,
                        confirm_allergies=form.cleaned_data.get("confirm_allergies", False),
                        expected_revision=_revision(request),
                    )
            except Conflict as error:
                if error.code == "allergy":
                    form = DeliverForm({"channel": channel}, ask_allergies=True, author=is_author)
                    form.add_error("confirm_allergies", str(error))
                elif error.code == "stale_revision":
                    messages.error(request, gettext("O plano mudou desde que a página abriu. Confira e repita."))
                    return redirect("med_nutrition:plan_deliver", organization_id, plan_id)
                else:
                    form.add_error(None, str(error))
            except InvalidInput as error:
                apply_errors(form, error.errors)
            except (NotFound, Forbidden):
                raise Http404 from None
            else:
                if channel == "print":
                    address = reverse("med_nutrition:plan", args=(organization_id, plan_id))
                    return redirect(f"{address}?print=1")
                messages.success(request, gettext("Plano enviado pelo portal."))
                return redirect("med_nutrition:plan", organization_id, plan_id)
    return render(
        request,
        "med_nutrition/plan_deliver.html",
        {
            **_frame(request, organization_id, info, title=gettext("Entregar o plano ao paciente")),
            "form": form,
            "is_author": is_author,
            "consequences": [
                gettext("Pelo portal, o %(code)s vira documento do prontuário e não muda mais.")
                % {"code": info.header.code},
                gettext("O dia e a forma da entrega ficam no plano."),
            ]
            if is_author and info.document_id is None
            else [gettext("O dia e a forma da entrega ficam no plano.")],
            "delivery": _delivery_text(info),
        },
        status=status,
    )


def _print_page(request: HttpRequest, organization_id: UUID, info: Any) -> HttpResponse:
    from applications.med_patients.service_api import PatientService

    try:
        patient = PatientService().header(actor=request.user, patient_id=info.header.patient_id)
    except NotFound:
        patient = None
    header = info.header
    dates = ""
    if header.starts_on and header.ends_on:
        dates = gettext("De %(start)s até %(end)s") % {"start": _day(header.starts_on), "end": _day(header.ends_on)}
    elif header.starts_on:
        dates = gettext("A partir de %(start)s") % {"start": _day(header.starts_on)}
    elif header.ends_on:
        dates = gettext("Até %(end)s") % {"end": _day(header.ends_on)}
    return render(
        request,
        "med_nutrition/plan_print.html",
        {
            "organization_id": organization_id,
            "info": info,
            "patient": patient,
            "practice": practice(request),
            "author_line": author(request, header.author_id),
            "dates": dates,
            "meals": _meal_rows(info),
        },
    )


SHOPPING_DAYS = (1, 3, 7, 14, 15, 30)


@never_cache
@clinic_page()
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
        {"organization_id": organization_id, "info": info, "day_options": SHOPPING_DAYS, "practice": practice(request)},
    )


# ---------------------------------------------------------------------------------------------- commands


@never_cache
@clinic_page()
def plan_template(request: HttpRequest, organization_id: UUID, plan_id: UUID) -> HttpResponse:
    """Save the plan's meals and foods as a template."""
    info = _plan(request, plan_id)
    form = TemplateSaveForm(request.POST or None)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    TemplateService().create_from_plan(
                        actor=request.user,
                        plan_id=plan_id,
                        name=form.cleaned_data["name"],
                        tags=form.tag_list(),
                        personal=form.cleaned_data["owner"] == "me",
                        idempotency_key=uuid4().hex,
                    )
            except InvalidInput as error:
                apply_errors(form, error.errors)
            except (NotFound, Forbidden):
                raise Http404 from None
            else:
                messages.success(request, gettext("Modelo salvo. Ele aparece ao montar um plano novo."))
                return redirect(
                    "med_nutrition:plan_edit" if info.writable else "med_nutrition:plan", organization_id, plan_id
                )
    return render(
        request,
        "med_nutrition/plan_template.html",
        {**_frame(request, organization_id, info, title=gettext("Salvar como modelo")), "form": form},
        status=status,
    )


def _describe_archive(request: HttpRequest, organization_id: UUID, plan_id: UUID) -> Confirmation | None:
    info = _plan(request, plan_id)
    if not info.sealed or info.header.status == "archived":
        return None
    return Confirmation(
        title=gettext("Arquivar o plano %(code)s") % {"code": info.header.code},
        message=gettext("Arquive quando o paciente deixa o plano e nenhum outro entra no lugar."),
        submit_label=gettext("Arquivar plano"),
        cancel_url=reverse("med_nutrition:plan", args=(organization_id, plan_id)),
        hidden={"revision": info.header.revision},
        consequences=(
            gettext("O plano deixa de ser o vigente e não volta a ser."),
            gettext("Ele continua no prontuário, para ler e imprimir."),
        ),
    )


@never_cache
@clinic_page()
@confirmation_step(_describe_archive)
def plan_archive(request: HttpRequest, organization_id: UUID, plan_id: UUID) -> HttpResponse:
    """Take a plan out of force without another in its place; said before it is done."""
    if request.method == "POST":
        try:
            with transaction.atomic():
                PlanService().archive(actor=request.user, plan_id=plan_id, expected_revision=_revision(request))
        except Conflict:
            messages.error(request, gettext("O plano mudou desde que a página abriu. Confira e repita."))
        except (NotFound, Forbidden):
            raise Http404 from None
        else:
            messages.success(request, gettext("Plano arquivado."))
    return redirect("med_nutrition:plan", organization_id, plan_id)


@never_cache
@clinic_page()
def plan_command(request: HttpRequest, organization_id: UUID, plan_id: UUID) -> HttpResponse:
    """ "Corrigir plano": a draft with everything of a finalized plan, which takes its place once finalized."""
    if request.method != "POST":
        return redirect("med_nutrition:plan", organization_id, plan_id)
    if request.POST.get("action") != "copy":
        raise Http404
    try:
        with transaction.atomic():
            info = PlanService().supersede(actor=request.user, plan_id=plan_id, idempotency_key=uuid4().hex)
    except Conflict as error:
        messages.error(request, str(error))
        return redirect("med_nutrition:plan", organization_id, plan_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    return redirect("med_nutrition:plan_edit", organization_id, info.header.sysid)
