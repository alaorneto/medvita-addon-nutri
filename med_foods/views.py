"""Pages of the food app: every read and write goes through ``FoodService`` (never a model).

The search goes by POST, so the typed term never lands in the URL, the history or a server log;
URLs carry only ``sysid``s. Who does not read the clinic's library gets 404 (the administrator
goes to the settings instead). The tables and the access live in Configuração > Nutrição (#105).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext
from django.views.decorators.http import require_GET, require_POST

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.views import tenant_page

from . import forms as food_forms
from .compute import FoodRef
from .models import LabelSource
from .nutrients import NUTRIENTS
from .service_api import CustomFoodInput, FoodService, RecipeInput, source_label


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


def _tabs(request: HttpRequest, organization_id: UUID, current: str) -> list[dict[str, Any]]:
    """The one row of tabs of the nutrition area, with ``current`` (a tab code) marked."""
    return [
        {
            "label": tab.label,
            "icon": tab.icon,
            "url": reverse(tab.url_name, args=(organization_id,)),
            "current": tab.code == current,
        }
        for tab in _service().library_tabs(actor=request.user)
    ]


def _crumbs(request: HttpRequest, organization_id: UUID, current: str, *titles: Any) -> list[dict[str, Any]]:
    """The way back of a page under a tab: "Nutrição", the tab, then ``titles`` (a text or ``(text, url)``)."""
    tabs = _tabs(request, organization_id, current)
    crumbs = [{"label": gettext("Nutrição"), "url": tabs[0]["url"]}] if tabs else []
    crumbs += [{"label": tab["label"], "url": tab["url"]} for tab in tabs if tab["current"]]
    for title in titles:
        crumbs.append({"label": title[0], "url": title[1]} if isinstance(title, tuple) else {"label": title})
    return crumbs


def _segments(organization_id: UUID, current: str) -> list[dict[str, Any]]:
    """ "Todos" and "Da clínica": two views of the same tab, "Alimentos"."""
    return [
        {"label": label, "url": reverse(name, args=(organization_id,)), "current": name == current}
        for name, label in (
            ("med_foods:food_search", gettext("Todos")),
            ("med_foods:custom_foods", gettext("Da clínica")),
        )
    ]


def _nutrient_rows(vector: tuple[tuple[str, Any], ...]) -> list[dict[str, Any]]:
    """Every registered nutrient with its value per 100 g, or ``None`` (unknown) — never zero."""
    values = dict(vector)
    return [
        {"label": item.label, "unit": item.unit, "value": values.get(item.code), "decimals": item.decimals}
        for item in NUTRIENTS
    ]


@require_GET
@tenant_page()
def home(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The menu item: the search for who uses the library, the settings while there is none."""
    try:
        _service().library(actor=request.user)
    except NotFound:
        if not _manager(request):
            raise Http404 from None
        return redirect("med_foods:settings", organization_id)
    return redirect("med_foods:food_search", organization_id)


@require_GET
@tenant_page()
def settings_tables(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Configuração > Nutrição > Alimentos: the composition tables in use, or the access while there is no library."""
    manager = _manager(request)
    try:
        sources = _service().sources(actor=request.user)
        ready = True
    except NotFound:
        if not manager:
            raise Http404 from None
        sources, ready = (), _service().is_set_up(actor=request.user)
    return render(
        request,
        "med_foods/settings_tables.html",
        _context(organization_id, sources=sources, ready=ready, manager=manager),
    )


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


@require_GET
def setup_moved(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    return redirect("med_foods:settings_access", organization_id)


@require_GET
def library_screen(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    return redirect("med_foods:settings", organization_id)


@tenant_page()
def settings_access(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The groups that use the library: the first save makes it, the next ones change who has it."""
    from skeleton.service_api.organizations import OrganizationService

    if not _manager(request):
        raise Http404
    service = _service()
    ready = service.is_set_up(actor=request.user)
    try:
        current = tuple(str(group) for group in service.access_groups(actor=request.user)) if ready else ()
    except NotFound:
        raise Http404 from None
    groups = OrganizationService().groups(actor=request.user, page_size=100).items
    initial = {"member_groups": list(current)} if ready else _profile_initial(request)
    form = food_forms.SetupForm(request.POST or None, groups=groups, initial=initial)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            chosen = tuple(UUID(value) for value in form.cleaned_data["member_groups"])
            try:
                with transaction.atomic():
                    if ready:
                        service.set_access_groups(
                            actor=request.user,
                            group_ids=chosen,
                            expected_group_ids=tuple(request.POST.get("shown", "").split()),
                        )
                    else:
                        service.setup(
                            actor=request.user,
                            member_group_ids=chosen,
                            idempotency_key=f"page-setup-{organization_id}",
                        )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                food_forms.apply_service_errors(form, error)
            except Conflict:
                messages.error(request, gettext("O acesso mudou enquanto você editava. Confira e salve de novo."))
                return redirect("med_foods:settings_access", organization_id)
            else:
                messages.success(request, gettext("Acesso aos alimentos salvo."))
                return redirect("med_foods:settings", organization_id)
    context = _context(organization_id, form=form, ready=ready, shown=" ".join(current))
    return render(request, "med_foods/settings_access.html", context, status=status)


@tenant_page()
def food_search(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    library = _library(request)
    service = _service()
    groups = service.groups(actor=request.user)
    form = food_forms.SearchForm(
        request.POST if request.method == "POST" else None,
        sources=service.sources(actor=request.user),
        groups=groups,
    )
    hits = None
    status = 200
    if request.method == "POST":
        if form.is_valid():
            source = form.cleaned_data["source"]
            # An emptied field without a filter goes back to the page as it opens, not to the first 50 foods.
            if form.cleaned_data["q"].strip() or source or form.cleaned_data["group"]:
                try:
                    hits = service.search(
                        actor=request.user,
                        query=form.cleaned_data["q"],
                        sources=() if source == "custom" else (source,) if source else None,
                        group=form.cleaned_data["group"] or None,
                        include_own=source in ("", "custom"),
                    )
                except InvalidInput as error:
                    for problem in error.errors.get("query", [gettext("Confira a busca.")]):
                        form.add_error("q", problem)
                    status = 400
        else:
            status = 400
    names = {item.code: item.name for item in groups}
    rows = [
        {
            "hit": hit,
            "url": _food_url(organization_id, hit.ref),
            "source": source_label(hit.source_code, hit.source_version),
            "group": names.get(hit.group_code, ""),
        }
        for hit in hits or ()
    ]
    return render(
        request,
        "med_foods/search.html",
        _context(
            organization_id,
            form=form,
            rows=rows,
            searched=hits is not None,
            term=" ".join(form.cleaned_data.get("q", "").split()) if form.is_bound and form.is_valid() else "",
            writable=library.writable,
            tabs=_tabs(request, organization_id, "med_foods.foods"),
            segments=_segments(organization_id, "med_foods:food_search"),
        ),
        status=status,
    )


def _food_url(organization_id: UUID, ref: str) -> str:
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
            organization_id,
            vector=vector,
            source=source_label(vector.source_code, vector.source_version),
            nutrients=_nutrient_rows(vector.nutrients),
            own=None,
            measure_form=None,
            breadcrumbs=_crumbs(request, organization_id, "med_foods.foods", vector.name),
        ),
    )


@tenant_page()
def custom_foods(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    library = _library(request)
    foods = _service().custom_foods(actor=request.user, include_inactive=True)
    rows = [{"food": item, "energy": dict(item.nutrients).get("energy_kcal")} for item in foods]
    context = _context(
        organization_id,
        library=library,
        rows=rows,
        tabs=_tabs(request, organization_id, "med_foods.foods"),
        segments=_segments(organization_id, "med_foods:custom_foods"),
    )
    return render(request, "med_foods/custom_foods.html", context)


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
    groups = _service().groups(actor=request.user)
    # "Cadastrar" of an empty search brings the typed name, by POST: it never goes in an address.
    named = request.POST.get("action") == "name"
    if named:
        form = food_forms.CustomFoodForm(
            initial={"name": request.POST.get("name", "")[:100].strip(), "label_source": LabelSource.LABEL},
            groups=groups,
        )
    else:
        form = food_forms.CustomFoodForm(request.POST or None, groups=groups)
    status = 200
    if request.method == "POST" and not named:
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
    crumbs = _crumbs(request, organization_id, "med_foods.foods", gettext("Novo alimento"))
    return render(
        request,
        "med_foods/custom_food_edit.html",
        _context(organization_id, form=form, food=None, breadcrumbs=crumbs),
        status=status,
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
            breadcrumbs=_crumbs(request, organization_id, "med_foods.foods", own.name),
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
    crumbs = _crumbs(
        request,
        organization_id,
        "med_foods.foods",
        (own.name, reverse("med_foods:custom_food", args=(organization_id, food_id))),
        gettext("Editar"),
    )
    return render(
        request,
        "med_foods/custom_food_edit.html",
        _context(organization_id, form=form, food=own, breadcrumbs=crumbs),
        status=status,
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
    context = _context(
        organization_id, library=library, rows=rows, tabs=_tabs(request, organization_id, "med_foods.recipes")
    )
    return render(request, "med_foods/recipes.html", context)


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
    crumbs = _crumbs(request, organization_id, "med_foods.recipes", gettext("Nova receita"))
    return render(
        request,
        "med_foods/recipe_edit.html",
        _context(organization_id, form=form, recipe=None, breadcrumbs=crumbs),
        status=status,
    )


MACROS = ("energy_kcal", "protein_g", "carbohydrate_g", "lipid_g", "fiber_g")


def _serving_rows(info: Any) -> list[dict[str, Any]]:
    """Energy, macronutrients and fibre of one serving, with how many ingredients lack the value."""
    if info.totals is None:
        return []
    serving = dict(info.totals.per_serving)
    by_code = {item.code: item for item in NUTRIENTS}
    return [
        {
            "label": by_code[code].label,
            "unit": by_code[code].unit,
            "value": serving.get(code),
            "decimals": by_code[code].decimals,
            "missing": sum(1 for item in info.items if code not in dict(item.nutrients))
            if code in info.totals.incomplete
            else 0,
        }
        for code in MACROS
    ]


@tenant_page()
def recipe(request: HttpRequest, organization_id: UUID, recipe_id: UUID) -> HttpResponse:
    """The recipe: ingredients, one serving beside them and, for who edits, the search with the amount beside it.

    The search goes by POST (``action=search``), like the food search; the button of a result (``add``) sends its
    reference with the amount already typed.
    """
    try:
        info = _service().recipe(actor=request.user, recipe_id=recipe_id)
    except NotFound:
        raise Http404 from None
    writable = _service().library(actor=request.user).writable
    term = request.POST.get("q", "")[: food_forms.SEARCH_LENGTH]
    search_error = grams_error = ""
    hits = None
    status = 200
    if request.method == "POST":
        if not writable:
            raise Http404
        adding = food_forms.IngredientForm({"ref": request.POST.get("add"), "grams": request.POST.get("grams")})
        if "add" in request.POST and adding.is_valid():
            try:
                with transaction.atomic():
                    _service().add_recipe_item(
                        actor=request.user,
                        recipe_id=recipe_id,
                        ref=adding.cleaned_data["ref"],
                        grams=adding.cleaned_data["grams"],
                        expected_revision=_revision(request),
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                for problem in [text for texts in error.errors.values() for text in texts]:
                    messages.error(request, problem)
            except Conflict:
                messages.error(request, gettext("Outra pessoa alterou esta receita. Confira e tente de novo."))
            else:
                messages.success(request, gettext("Ingrediente acrescentado."))
            return redirect("med_foods:recipe", organization_id, recipe_id)
        if "add" in request.POST:
            status = 400
            grams_error = " ".join(adding.errors.get("grams", []))
        if term.strip():
            try:
                found = _service().search(actor=request.user, query=term, limit=20)
            except InvalidInput as error:
                search_error = " ".join(error.errors.get("query", []))
                status = 400
            else:
                hits = [
                    {"hit": hit, "source": source_label(hit.source_code, hit.source_version)}
                    for hit in found
                    if not hit.ref.startswith("r:")
                ]
    totals = dict(info.totals.per_100g) if info.totals else {}
    return render(
        request,
        "med_foods/recipe.html",
        _context(
            organization_id,
            recipe=info,
            nutrients=_recipe_rows(info),
            serving_rows=_serving_rows(info),
            serving_grams=info.totals.serving_grams if info.totals else None,
            yield_grams=info.totals.yield_grams if info.totals else None,
            energy_100g=totals.get("energy_kcal"),
            writable=writable,
            term=term,
            grams=request.POST.get("grams", "")[:20],
            search_error=search_error,
            grams_error=grams_error,
            hits=hits,
            breadcrumbs=_crumbs(request, organization_id, "med_foods.recipes", info.name),
        ),
        status=status,
    )


@require_POST
@tenant_page()
def recipe_quantities(request: HttpRequest, organization_id: UUID, recipe_id: UUID) -> HttpResponse:
    """The grams typed in the rows of the ingredients, saved together."""
    from .nutrients import to_decimal

    try:
        grams = tuple(
            (UUID(name.removeprefix("grams-")), to_decimal(value))
            for name, value in request.POST.items()
            if name.startswith("grams-")
        )
        with transaction.atomic():
            _service().set_recipe_quantities(
                actor=request.user, recipe_id=recipe_id, grams=grams, expected_revision=_revision(request)
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except (InvalidInput, ValueError, ArithmeticError):
        messages.error(request, gettext("Nada foi salvo: use um número maior que zero em cada quantidade."))
    except Conflict:
        messages.error(request, gettext("Outra pessoa alterou esta receita. Confira e tente de novo."))
    else:
        messages.success(request, gettext("Quantidades salvas."))
    return redirect("med_foods:recipe", organization_id, recipe_id)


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
    crumbs = _crumbs(
        request,
        organization_id,
        "med_foods.recipes",
        (info.name, reverse("med_foods:recipe", args=(organization_id, recipe_id))),
        gettext("Editar"),
    )
    return render(
        request,
        "med_foods/recipe_edit.html",
        _context(organization_id, form=form, recipe=info, breadcrumbs=crumbs),
        status=status,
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
