"""Pages of the food app: every read and write goes through ``FoodService`` (never a model).

The search goes by POST, so the typed term never lands in the URL, the history or a server log;
URLs carry only ``sysid``s. Who does not read the clinic's library gets 404 (the administrator
sees the setup instead).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext
from django.views.decorators.http import require_GET, require_POST

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.views import tenant_page

from . import forms as food_forms
from .compute import FoodRef
from .models import LabelSource
from .nutrients import NUTRIENTS
from .service_api import CustomFoodInput, FoodService, RecipeInput


def _service() -> FoodService:
    return FoodService()


def _manager(request: HttpRequest) -> bool:
    from skeleton.service_api.access import AccessService

    return "access.manage" in AccessService().capabilities(actor=request.user)


def _library(request: HttpRequest) -> Any:
    try:
        return _service().library(actor=request.user)
    except NotFound:
        raise Http404 from None


def _context(organization_id: UUID, **values: Any) -> dict[str, Any]:
    return {"organization_id": organization_id, **values}


def _nutrient_rows(vector: tuple[tuple[str, Any], ...]) -> list[dict[str, Any]]:
    """Every registered nutrient with its value per 100 g, or ``None`` (unknown) — never zero."""
    values = dict(vector)
    return [
        {"label": item.label, "unit": item.unit, "value": values.get(item.code), "decimals": item.decimals}
        for item in NUTRIENTS
    ]


@tenant_page()
def home(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    try:
        library = _service().library(actor=request.user)
    except NotFound:
        if not _manager(request):
            raise Http404 from None
        return render(request, "med_foods/home.html", _context(organization_id, library=None, manager=True))
    context = _context(
        organization_id,
        library=library,
        manager=_manager(request),
        sources=_service().sources(actor=request.user),
        own_count=len(_service().custom_foods(actor=request.user)),
        recipe_count=len(_service().recipes(actor=request.user)),
    )
    return render(request, "med_foods/home.html", context)


def _profile_initial(request: HttpRequest) -> dict[str, list[str]]:
    from skeleton.service_api.access import AccessService

    if request.method == "POST":
        return {}
    access = AccessService()
    initial = {}
    for field, profile_ids in food_forms.SetupForm.profile_defaults.items():
        groups = (access.profile_group(actor=request.user, profile_id=profile_id) for profile_id in profile_ids)
        initial[field] = [str(group.sysid) for group in groups if group is not None]
    return initial


@tenant_page()
def setup_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    from skeleton.service_api.organizations import OrganizationService

    if not _manager(request):
        raise Http404
    groups = OrganizationService().groups(actor=request.user, page_size=100).items
    form = food_forms.SetupForm(request.POST or None, groups=groups, initial=_profile_initial(request))
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    _service().setup(
                        actor=request.user,
                        member_group_ids=tuple(UUID(value) for value in form.cleaned_data["member_groups"]),
                        idempotency_key=f"page-setup-{organization_id}",
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                food_forms.apply_service_errors(form, error)
            except Conflict:
                form.add_error(None, gettext("A biblioteca de alimentos já foi configurada."))
            else:
                messages.success(request, gettext("Biblioteca de alimentos configurada."))
                return redirect("med_foods:home", organization_id)
    return render(request, "med_foods/setup.html", _context(organization_id, form=form), status=status)


@require_GET
def library_screen(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The tab in Configuração > Nutrição: the loaded tables, or the setup while there is no library."""
    return redirect("med_foods:home", organization_id)


@tenant_page()
def food_search(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    _library(request)
    service = _service()
    form = food_forms.SearchForm(
        request.POST if request.method == "POST" else None,
        sources=service.sources(actor=request.user),
        groups=service.groups(actor=request.user),
    )
    hits = None
    status = 200
    if request.method == "POST":
        if form.is_valid():
            source = form.cleaned_data["source"]
            try:
                hits = service.search(
                    actor=request.user,
                    query=form.cleaned_data["q"],
                    sources=(source,) if source and source != "custom" else None,
                    group=form.cleaned_data["group"] or None,
                    include_own=source in ("", "custom"),
                )
            except InvalidInput as error:
                food_forms.apply_service_errors(form, error)
                status = 400
            if source == "custom" and hits is not None:
                hits = tuple(hit for hit in hits if hit.own)
        else:
            status = 400
    rows = [{"hit": hit, "url": _food_url(organization_id, hit.ref)} for hit in hits or ()]
    return render(
        request,
        "med_foods/search.html",
        _context(organization_id, form=form, rows=rows, searched=hits is not None),
        status=status,
    )


def _food_url(organization_id: UUID, ref: str) -> str:
    from django.urls import reverse

    parsed = FoodRef(ref[0], UUID(ref[2:]))
    name = {"g": "med_foods:food", "c": "med_foods:custom_food", "r": "med_foods:recipe"}[parsed.kind]
    return reverse(name, args=(organization_id, parsed.sysid))


@tenant_page()
def food(request: HttpRequest, organization_id: UUID, food_id: UUID) -> HttpResponse:
    try:
        (vector,) = _service().food_vectors(actor=request.user, refs=(str(FoodRef("g", food_id)),))
    except NotFound:
        raise Http404 from None
    return render(
        request,
        "med_foods/food.html",
        _context(
            organization_id, vector=vector, nutrients=_nutrient_rows(vector.nutrients), own=None, measure_form=None
        ),
    )


@tenant_page()
def custom_foods(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    library = _library(request)
    foods = _service().custom_foods(actor=request.user, include_inactive=True)
    rows = [{"food": item, "energy": dict(item.nutrients).get("energy_kcal")} for item in foods]
    return render(request, "med_foods/custom_foods.html", _context(organization_id, library=library, rows=rows))


def _save_food(request: HttpRequest, form: Any, food: Any = None) -> Any:
    values = form.cleaned_data
    source = values["label_source"]
    if food is not None and food.label_source == LabelSource.LABEL and source == LabelSource.MANUAL:
        source = LabelSource.LABEL  # an edited label keeps its origin; the form shows it per 100 g
    data = CustomFoodInput(
        name=values["name"],
        brand=values["brand"],
        group_code=values["group_code"],
        serving_grams=values["serving_grams"],
        serving_label=values["serving_label"],
        nutrients=form.per_100g(),
        label_source=source,
    )
    if food is None:
        return _service().create_custom_food(actor=request.user, data=data)
    return _service().update_custom_food(
        actor=request.user, food_id=food.sysid, data=data, expected_revision=_revision(request)
    )


def _revision(request: HttpRequest) -> int:
    try:
        return int(request.POST.get("revision", ""))
    except ValueError:
        return 0


@tenant_page()
def custom_food_new(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    library = _library(request)
    if not library.writable:
        raise Http404
    form = food_forms.CustomFoodForm(request.POST or None, groups=_service().groups(actor=request.user))
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    created = _save_food(request, form)
            except InvalidInput as error:
                food_forms.apply_service_errors(form, error)
            except (NotFound, Forbidden):
                raise Http404 from None
            else:
                messages.success(request, gettext("Alimento cadastrado."))
                return redirect("med_foods:custom_food", organization_id, created.sysid)
    return render(
        request, "med_foods/custom_food_edit.html", _context(organization_id, form=form, food=None), status=status
    )


@tenant_page()
def custom_food(request: HttpRequest, organization_id: UUID, food_id: UUID) -> HttpResponse:
    try:
        own = _service().custom_food(actor=request.user, food_id=food_id)
        (vector,) = _service().food_vectors(actor=request.user, refs=(own.ref,))
    except NotFound:
        raise Http404 from None
    library = _service().library(actor=request.user)
    form = food_forms.MeasureForm(request.POST or None) if library.writable else None
    status = 200
    if request.method == "POST":
        status = 400
        if form is None:
            raise Http404
        if form.is_valid():
            try:
                with transaction.atomic():
                    _service().add_custom_measure(
                        actor=request.user,
                        ref=own.ref,
                        label=form.cleaned_data["label"],
                        grams=form.cleaned_data["grams"],
                    )
            except InvalidInput as error:
                food_forms.apply_service_errors(form, error)
            except Conflict:
                form.add_error("label", gettext("Já existe uma medida com este nome para este alimento."))
            else:
                messages.success(request, gettext("Medida cadastrada."))
                return redirect("med_foods:custom_food", organization_id, food_id)
    return render(
        request,
        "med_foods/food.html",
        _context(
            organization_id,
            vector=vector,
            nutrients=_nutrient_rows(vector.nutrients),
            own=own,
            writable=library.writable,
            measure_form=form,
        ),
        status=status,
    )


@tenant_page()
def custom_food_edit(request: HttpRequest, organization_id: UUID, food_id: UUID) -> HttpResponse:
    try:
        own = _service().custom_food(actor=request.user, food_id=food_id)
    except NotFound:
        raise Http404 from None
    if not _service().library(actor=request.user).writable:
        raise Http404
    groups = _service().groups(actor=request.user)
    if request.method == "POST":
        form = food_forms.CustomFoodForm(request.POST, groups=groups)
    else:
        form = food_forms.CustomFoodForm(initial=food_forms.CustomFoodForm.initial_for(own), groups=groups)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    _save_food(request, form, own)
            except InvalidInput as error:
                food_forms.apply_service_errors(form, error)
            except Conflict:
                messages.error(request, gettext("Outra pessoa alterou este alimento. Confira e salve de novo."))
                return redirect("med_foods:custom_food_edit", organization_id, food_id)
            except (NotFound, Forbidden):
                raise Http404 from None
            else:
                messages.success(request, gettext("Alimento salvo."))
                return redirect("med_foods:custom_food", organization_id, food_id)
    return render(
        request, "med_foods/custom_food_edit.html", _context(organization_id, form=form, food=own), status=status
    )


@require_POST
@tenant_page()
def custom_food_active(request: HttpRequest, organization_id: UUID, food_id: UUID) -> HttpResponse:
    active = request.POST.get("active") == "1"
    try:
        _service().set_custom_food_active(
            actor=request.user, food_id=food_id, active=active, expected_revision=_revision(request)
        )
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict:
        messages.error(request, gettext("Outra pessoa alterou este alimento. Confira e tente de novo."))
    else:
        messages.success(request, gettext("Alimento reativado.") if active else gettext("Alimento desativado."))
    return redirect("med_foods:custom_food", organization_id, food_id)


@require_POST
@tenant_page()
def measure_remove(request: HttpRequest, organization_id: UUID, food_id: UUID, measure_id: UUID) -> HttpResponse:
    try:
        _service().remove_custom_measure(
            actor=request.user, measure_id=measure_id, expected_revision=_revision(request)
        )
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict:
        messages.error(request, gettext("Outra pessoa alterou esta medida. Confira e tente de novo."))
    else:
        messages.success(request, gettext("Medida removida."))
    return redirect("med_foods:custom_food", organization_id, food_id)


# ---------------------------------------------------------------------- recipes (RF-21, #91)


def _recipe_rows(info: Any) -> list[dict[str, Any]]:
    """Every registered nutrient of the recipe: total, per serving and per 100 g; ``None`` is unknown."""
    if info.totals is None:
        return []
    total = dict(info.totals.total)
    serving = dict(info.totals.per_serving)
    hundred = dict(info.totals.per_100g)
    return [
        {
            "label": item.label,
            "unit": item.unit,
            "decimals": item.decimals,
            "total": total.get(item.code),
            "serving": serving.get(item.code),
            "hundred": hundred.get(item.code),
            "incomplete": item.code in info.totals.incomplete,
        }
        for item in NUTRIENTS
    ]


@tenant_page()
def recipes(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    library = _library(request)
    found = _service().recipes(actor=request.user, include_inactive=True)
    rows = []
    for item in found:
        energy = dict(item.totals.per_serving).get("energy_kcal") if item.totals else None
        rows.append({"recipe": item, "energy": energy})
    return render(request, "med_foods/recipes.html", _context(organization_id, library=library, rows=rows))


def _recipe_input(form: Any) -> RecipeInput:
    values = form.cleaned_data
    return RecipeInput(
        name=values["name"],
        servings=values["servings"],
        yield_grams=values["yield_grams"],
        instructions=values["instructions"],
        group_code=values["group_code"],
    )


@tenant_page()
def recipe_new(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    library = _library(request)
    if not library.writable:
        raise Http404
    form = food_forms.RecipeForm(request.POST or None, groups=_service().groups(actor=request.user))
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    created = _service().create_recipe(actor=request.user, data=_recipe_input(form))
            except InvalidInput as error:
                food_forms.apply_service_errors(form, error)
            except (NotFound, Forbidden):
                raise Http404 from None
            else:
                messages.success(request, gettext("Receita cadastrada. Acrescente os ingredientes."))
                return redirect("med_foods:recipe", organization_id, created.sysid)
    return render(
        request, "med_foods/recipe_edit.html", _context(organization_id, form=form, recipe=None), status=status
    )


@tenant_page()
def recipe(request: HttpRequest, organization_id: UUID, recipe_id: UUID) -> HttpResponse:
    """The recipe: totals, ingredients and, for who edits, the search and the addition of an ingredient.

    The search goes by POST (``action=search``), like the food search; ``action=add`` adds a hit.
    """
    try:
        info = _service().recipe(actor=request.user, recipe_id=recipe_id)
    except NotFound:
        raise Http404 from None
    writable = _service().library(actor=request.user).writable
    search_form = food_forms.IngredientSearchForm(request.POST if request.POST.get("action") == "search" else None)
    hits = None
    status = 200
    if request.method == "POST":
        if not writable:
            raise Http404
        action = request.POST.get("action")
        if action == "search":
            if search_form.is_valid():
                try:
                    found = _service().search(actor=request.user, query=search_form.cleaned_data["q"], limit=20)
                except InvalidInput as error:
                    food_forms.apply_service_errors(search_form, error)
                    status = 400
                else:
                    hits = tuple(hit for hit in found if not hit.ref.startswith("r:"))
            else:
                status = 400
        elif action == "add":
            try:
                with transaction.atomic():
                    _service().add_recipe_item(
                        actor=request.user,
                        recipe_id=recipe_id,
                        ref=request.POST.get("ref", ""),
                        grams=request.POST.get("grams", ""),
                        expected_revision=_revision(request),
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                for messages_list in error.errors.values():
                    for message in messages_list:
                        messages.error(request, message)
            except Conflict:
                messages.error(request, gettext("Outra pessoa alterou esta receita. Confira e tente de novo."))
            else:
                messages.success(request, gettext("Ingrediente acrescentado."))
            return redirect("med_foods:recipe", organization_id, recipe_id)
        else:
            raise Http404
    return render(
        request,
        "med_foods/recipe.html",
        _context(
            organization_id,
            recipe=info,
            nutrients=_recipe_rows(info),
            writable=writable,
            search_form=search_form if writable else None,
            hits=hits,
        ),
        status=status,
    )


@tenant_page()
def recipe_edit(request: HttpRequest, organization_id: UUID, recipe_id: UUID) -> HttpResponse:
    try:
        info = _service().recipe(actor=request.user, recipe_id=recipe_id)
    except NotFound:
        raise Http404 from None
    if not _service().library(actor=request.user).writable:
        raise Http404
    groups = _service().groups(actor=request.user)
    if request.method == "POST":
        form = food_forms.RecipeForm(request.POST, groups=groups)
    else:
        form = food_forms.RecipeForm(initial=food_forms.RecipeForm.initial_for(info), groups=groups)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    _service().update_recipe(
                        actor=request.user,
                        recipe_id=recipe_id,
                        data=_recipe_input(form),
                        expected_revision=_revision(request),
                    )
            except InvalidInput as error:
                food_forms.apply_service_errors(form, error)
            except Conflict:
                messages.error(request, gettext("Outra pessoa alterou esta receita. Confira e salve de novo."))
                return redirect("med_foods:recipe_edit", organization_id, recipe_id)
            except (NotFound, Forbidden):
                raise Http404 from None
            else:
                messages.success(request, gettext("Receita salva."))
                return redirect("med_foods:recipe", organization_id, recipe_id)
    return render(
        request, "med_foods/recipe_edit.html", _context(organization_id, form=form, recipe=info), status=status
    )


@require_POST
@tenant_page()
def recipe_active(request: HttpRequest, organization_id: UUID, recipe_id: UUID) -> HttpResponse:
    active = request.POST.get("active") == "1"
    try:
        _service().set_recipe_active(
            actor=request.user, recipe_id=recipe_id, active=active, expected_revision=_revision(request)
        )
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict:
        messages.error(request, gettext("Outra pessoa alterou esta receita. Confira e tente de novo."))
    else:
        messages.success(request, gettext("Receita reativada.") if active else gettext("Receita desativada."))
    return redirect("med_foods:recipe", organization_id, recipe_id)


@require_POST
@tenant_page()
def recipe_item_remove(request: HttpRequest, organization_id: UUID, recipe_id: UUID, item_id: UUID) -> HttpResponse:
    try:
        _service().remove_recipe_item(
            actor=request.user, recipe_id=recipe_id, item_id=item_id, expected_revision=_revision(request)
        )
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict:
        messages.error(request, gettext("Outra pessoa alterou esta receita. Confira e tente de novo."))
    else:
        messages.success(request, gettext("Ingrediente removido."))
    return redirect("med_foods:recipe", organization_id, recipe_id)
