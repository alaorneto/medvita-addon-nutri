"""Service API of the food app: the only module other apps may import (docs/service-api.md).

Every method reads the clinic's library first: without reading it, the actor gets ``NotFound``
(default deny), also for the global tables. Global foods are referenced as ``g:<sysid>``, the
clinic's own as ``c:<sysid>`` and its recipes as ``r:<sysid>`` (#91); a reference of another
organization answers like an unknown one.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.utils.translation import gettext

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound, ServiceAPI, as_uuid, service_method

from . import common
from .compute import (
    ComputeError,
    FoodRef,
    ItemInput,
    Nutrient,
    NutrientTotals,
    RecipeTotals,
    fold,
    nutrients,
    parse_ref,
    per_100g,
    recipe_totals,
    round_output,
    sum_items,
)
from .models import (
    CustomFood,
    CustomMeasure,
    Food,
    FoodGroup,
    FoodLibrary,
    FoodSource,
    HouseholdMeasure,
    LabelSource,
    Recipe,
    RecipeItem,
    SourceCode,
)
from .nutrients import CODES, read_vector
from .registration import LIBRARY_TABLE

APP_LABEL = "med_foods"
MAX_REFS = 200
# The clinic's own foods have no table version: the snapshot keeps the revision it was read at.
CUSTOM_SOURCE = "custom"

__all__ = [
    # The pure sums of the food app, part of the contract (they read no database).
    "ItemInput",
    "Nutrient",
    "NutrientTotals",
    "nutrients",
    "per_100g",
    "round_output",
    "sum_items",
    "CustomFoodInfo",
    "CustomFoodInput",
    "FoodGroupInfo",
    "FoodHit",
    "FoodLibraryInfo",
    "FoodService",
    "FoodSourceInfo",
    "FoodVector",
    "LibraryTab",
    "LibraryTabInfo",
    "MeasureInfo",
    "RecipeInfo",
    "RecipeInput",
    "RecipeItemInfo",
    "RecipeTotals",
    "RecipeTotalsInfo",
    "recipe_totals",
    "register_library_tab",
    "source_label",
]


@dataclass(frozen=True, slots=True)
class LibraryTab:
    """A screen another app adds to the row of tabs of the library ("Alimentos", "Receitas"): ``register_library_tab``.

    ``code`` is ``"<app_label>.<slug>"``; ``url_name`` takes only the organization; ``icon`` is an icon of the
    core; ``visible(actor=...)`` only hides the tab, the screen authorizes by itself.
    """

    code: str
    label: Any
    url_name: str
    order: int
    icon: str = "rectangle-stack"
    visible: Callable[..., bool] | None = None


@dataclass(frozen=True, slots=True)
class LibraryTabInfo:
    code: str
    label: str
    url_name: str
    order: int
    icon: str


_library_tabs: dict[str, LibraryTab] = {}


def register_library_tab(tab: LibraryTab) -> None:
    """Register in ``AppConfig.ready()``; the same tab again is accepted, another one under its code is refused."""
    from django.core.exceptions import ImproperlyConfigured

    if not isinstance(tab, LibraryTab) or tab.code.count(".") != 1:
        raise ImproperlyConfigured("Use LibraryTab with a code '<app_label>.<slug>'.")
    if _library_tabs.setdefault(tab.code, tab) != tab:
        raise ImproperlyConfigured(f"Library tab {tab.code!r} is already registered.")


def source_label(source_code: str, source_version: str) -> str:
    """Where a food came from, as a person reads it: "TACO 4ed", "POF 2008-2009" or "Da clínica"."""
    if source_code == CUSTOM_SOURCE:
        return gettext("Da clínica")
    return f"{source_code.upper()} {source_version.removeprefix(source_code + '-')}".strip()


@dataclass(frozen=True, slots=True)
class FoodLibraryInfo:
    sysid: UUID
    name: str
    is_default: bool
    revision: int
    writable: bool


@dataclass(frozen=True, slots=True)
class FoodSourceInfo:
    sysid: UUID
    code: str
    version: str
    name: str
    citation: str
    license_note: str
    loaded_at: datetime
    is_current: bool


@dataclass(frozen=True, slots=True)
class FoodGroupInfo:
    code: str
    name: str
    exchange_basis_kcal: Decimal
    catalog_version: str


@dataclass(frozen=True, slots=True)
class MeasureInfo:
    """A household measure of a food; ``sysid`` is ``None`` for the serving of a label."""

    sysid: UUID | None
    ref: str
    label: str
    grams: Decimal
    own: bool
    revision: int = 0


@dataclass(frozen=True, slots=True)
class FoodHit:
    ref: str
    name: str
    source_code: str
    source_version: str
    group_code: str
    energy_kcal: Decimal | None
    own: bool


@dataclass(frozen=True, slots=True)
class FoodVector:
    """What another app photographs when it stores an item: name, source version and nutrients per 100 g."""

    ref: str
    name: str
    source_code: str
    source_version: str
    group_code: str
    edible_fraction: Decimal | None
    nutrients: tuple[tuple[str, Decimal], ...]
    measures: tuple[MeasureInfo, ...]

    def nutrient_map(self) -> dict[str, Decimal]:
        return dict(self.nutrients)


@dataclass(frozen=True, slots=True)
class CustomFoodInput:
    """A food of the clinic. ``nutrients`` are per 100 g: pairs ``(code, value)``; a missing code is unknown."""

    name: str
    brand: str = ""
    group_code: str = ""
    serving_grams: Decimal | None = None
    serving_label: str = ""
    nutrients: tuple[tuple[str, Decimal], ...] = ()
    label_source: str = LabelSource.MANUAL


@dataclass(frozen=True, slots=True)
class CustomFoodInfo:
    sysid: UUID
    ref: str
    library_id: UUID
    name: str
    brand: str
    group_code: str
    serving_grams: Decimal | None
    serving_label: str
    nutrients: tuple[tuple[str, Decimal], ...]
    label_source: str
    is_active: bool
    revision: int


@dataclass(frozen=True, slots=True)
class RecipeInput:
    """A recipe of the clinic: ``yield_grams`` is the weight after preparation (empty: the sum of the ingredients)."""

    name: str
    servings: int = 1
    yield_grams: Decimal | None = None
    instructions: str = ""
    group_code: str = ""


@dataclass(frozen=True, slots=True)
class RecipeItemInfo:
    """An ingredient, with the photograph of the food taken when it was added."""

    sysid: UUID
    ref: str
    name: str
    grams: Decimal
    position: int
    nutrients: tuple[tuple[str, Decimal], ...]


@dataclass(frozen=True, slots=True)
class RecipeTotalsInfo:
    """The totals of a recipe, unrounded: whole, per serving and per 100 g; ``incomplete`` as in ``NutrientTotals``."""

    total: tuple[tuple[str, Decimal], ...]
    per_serving: tuple[tuple[str, Decimal], ...]
    per_100g: tuple[tuple[str, Decimal], ...]
    grams: Decimal
    yield_grams: Decimal
    serving_grams: Decimal
    incomplete: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RecipeInfo:
    """A recipe with its ingredients and totals; ``totals`` is ``None`` while it has no ingredient.

    ``nutrients`` is what a plan photographs (per 100 g, only the complete nutrients).
    """

    sysid: UUID
    ref: str
    library_id: UUID
    name: str
    servings: int
    yield_grams: Decimal | None
    instructions: str
    group_code: str
    is_active: bool
    revision: int
    nutrients: tuple[tuple[str, Decimal], ...]
    serving_grams: Decimal | None
    items: tuple[RecipeItemInfo, ...]
    totals: RecipeTotalsInfo | None


def _vector(stored: dict | None) -> tuple[tuple[str, Decimal], ...]:
    return tuple(read_vector(stored).items())


def _library_info(row: FoodLibrary, *, writable: bool) -> FoodLibraryInfo:
    return FoodLibraryInfo(row.pk, row.name, row.is_default, row.revision, writable)


def _source_info(row: FoodSource) -> FoodSourceInfo:
    return FoodSourceInfo(
        row.pk, row.code, row.version, row.name, row.citation, row.license_note, row.loaded_at, row.is_current
    )


def _custom_info(row: CustomFood) -> CustomFoodInfo:
    return CustomFoodInfo(
        row.pk,
        str(FoodRef("c", row.pk)),
        row.library_id,
        row.name,
        row.brand,
        row.group_code,
        row.serving_grams,
        row.serving_label,
        _vector(row.nutrients),
        row.label_source,
        row.is_active,
        row.revision,
    )


def _custom_version(row: CustomFood) -> str:
    return f"{CUSTOM_SOURCE}-r{row.revision}"


def _recipe_version(row: Recipe) -> str:
    return f"recipe-r{row.revision}"


def _item_info(row: RecipeItem) -> RecipeItemInfo:
    return RecipeItemInfo(row.pk, row.food_ref, row.food_name, row.grams, row.position, _vector(row.nutrients))


def _totals_info(totals: RecipeTotals | None) -> RecipeTotalsInfo | None:
    if totals is None:
        return None
    return RecipeTotalsInfo(
        totals.total.values,
        totals.per_serving,
        totals.per_100g,
        totals.grams,
        totals.yield_grams,
        totals.serving_grams,
        tuple(code for code in CODES if code in totals.incomplete),
    )


def _totals(row: Recipe, items: tuple[RecipeItemInfo, ...]) -> RecipeTotals | None:
    if not items:
        return None
    return recipe_totals(
        (ItemInput(item.grams, dict(item.nutrients)) for item in items),
        servings=row.servings,
        yield_grams=row.yield_grams,
    )


def _recipe_info(row: Recipe, items: tuple[RecipeItemInfo, ...]) -> RecipeInfo:
    return RecipeInfo(
        row.pk,
        str(FoodRef("r", row.pk)),
        row.library_id,
        row.name,
        row.servings,
        row.yield_grams,
        row.instructions,
        row.group_code,
        row.is_active,
        row.revision,
        _vector(row.nutrients),
        row.serving_grams,
        items,
        _totals_info(_totals(row, items)),
    )


def _readable_recipes(actor: Any) -> Any:
    from skeleton.access.policies import authorized_queryset

    return authorized_queryset(Recipe, user=actor, action="read")


def _recipe_items(actor: Any, recipe_ids: list[UUID]) -> dict[UUID, tuple[RecipeItemInfo, ...]]:
    """The ingredients of the recipes, one query whatever the number of recipes."""
    from skeleton.access.policies import authorized_queryset

    found: dict[UUID, list[RecipeItemInfo]] = {pk: [] for pk in recipe_ids}
    if recipe_ids:
        rows = authorized_queryset(RecipeItem, user=actor, action="read").filter(recipe_id__in=recipe_ids)
        for row in rows.order_by("position", "sysid"):
            found[row.recipe_id].append(_item_info(row))
    return {pk: tuple(items) for pk, items in found.items()}


def _writable_items(actor: Any) -> Any:
    from skeleton.access.policies import authorized_queryset

    return authorized_queryset(RecipeItem, user=actor, action="update")


def _refresh_recipe(actor: Any, row: Recipe, values: dict[str, Any] | None = None) -> RecipeInfo:
    """Save the changed fields and the recalculated vector and serving of the recipe (one save, one revision)."""
    from .services import nutrient_vector

    values = dict(values or {})
    original = {name: getattr(row, name) for name in values}
    for name, value in values.items():
        setattr(row, name, value)  # the totals use the new servings and yield
    items = _recipe_items(actor, [row.pk])[row.pk]
    totals = _totals(row, items)
    for name, value in original.items():
        setattr(row, name, value)  # so that apply_changes sees what changes
    try:
        vector = nutrient_vector(dict(totals.vector)) if totals else {}
    except InvalidInput:
        raise InvalidInput(
            {"yield_grams": [gettext("O rendimento deixa a receita com mais de 100 g por 100 g: confira o peso.")]}
        ) from None
    serving = None
    if totals is not None:
        from decimal import ROUND_HALF_EVEN

        serving = totals.serving_grams.quantize(Decimal("0.001"), rounding=ROUND_HALF_EVEN)
    values.update({"nutrients": vector, "serving_grams": serving})
    common.apply_changes(row, values)
    return _recipe_info(row, items)


def _library(actor: Any, *, write: bool = False) -> FoodLibrary:
    """The default library; ``NotFound`` when unreadable or not set up, ``Forbidden`` when only readable."""
    from skeleton.access.policies import authorized_queryset

    if write:
        found = authorized_queryset(FoodLibrary, user=actor, action="update").filter(is_default=True).first()
        if found is not None:
            return found
    found = authorized_queryset(FoodLibrary, user=actor, action="read").filter(is_default=True).first()
    if found is None:
        raise NotFound()
    if write:
        raise Forbidden()
    return found


def _default_library_id(*, lock: bool = False) -> UUID:
    """The clinic's library, for who manages its access (the caller checked it); the row lock orders two saves."""
    rows = FoodLibrary.objects.filter(is_default=True)
    found = (rows.select_for_update() if lock else rows).values_list("pk", flat=True).first()
    if found is None:
        raise NotFound()
    return found


def _writable(actor: Any, library: FoodLibrary) -> bool:
    from skeleton.access.policies import authorized_queryset

    return authorized_queryset(FoodLibrary, user=actor, action="update").filter(pk=library.pk).exists()


def _readable_custom(actor: Any) -> Any:
    from skeleton.access.policies import authorized_queryset

    return authorized_queryset(CustomFood, user=actor, action="read")


def _ref(value: object, field: str = "ref") -> FoodRef:
    try:
        return parse_ref(value)
    except ComputeError:
        raise InvalidInput({field: [gettext("Referência de alimento inválida.")]}) from None


def _refs(values: object) -> tuple[FoodRef, ...]:
    if not isinstance(values, tuple) or len(values) > MAX_REFS:
        raise InvalidInput({"refs": [gettext("Informe até 200 referências.")]})
    return tuple(dict.fromkeys(_ref(value, "refs") for value in values))


class FoodService(ServiceAPI):
    """Composition tables, the clinic's food library and the nutrients of foods for other apps."""

    app_label = APP_LABEL

    # ------------------------------------------------------------------ library

    @service_method(read_only=False, since="0.1.0")
    def setup(self, *, actor: Any, member_group_ids: tuple[UUID, ...] = (), idempotency_key: str) -> FoodLibraryInfo:
        """Create the clinic's food library and share it with groups.

        Autorização: a capacidade ``access.manage`` e ``create`` em med_foods.foodlibrary.
        Erros: Forbidden; InvalidInput para chave inválida ou mais de 20 grupos;
        Conflict("already_set_up") com uma biblioteca criada por outra chave.
        Efeitos: cria a biblioteca (privada, dono o ator), dá ao papel ``member`` leitura e alteração
        da tabela e concede leitura e alteração aos grupos. A mesma chave do mesmo ator devolve a já criada.
        """
        from skeleton.access.policies import has_table_permission
        from skeleton.service_api.access import AccessService
        from skeleton.tenancy.context import current_context

        key = common.key(idempotency_key)
        groups = common.group_ids(member_group_ids, "member_group_ids")
        common.require_access_manager(actor)
        if not has_table_permission(FoodLibrary, user=actor, action="create"):
            raise Forbidden()
        sysid = common.deterministic_id("library", actor, key)
        existing = FoodLibrary.objects.filter(pk=sysid).first()
        if existing is not None:
            return _library_info(existing, writable=True)
        if FoodLibrary.objects.filter(is_default=True).exists():
            raise Conflict("already_set_up")
        library = FoodLibrary(
            sysid=sysid,
            organization_id=current_context().organization_id,
            owner_id=actor.pk,
            visibility=FoodLibrary.Visibility.PRIVATE,
            is_default=True,
            name=gettext("Biblioteca de alimentos"),
        )
        library.save()
        access = AccessService()
        access.grant_member_table_access(actor=actor, table_key=LIBRARY_TABLE, actions=("read", "update"))
        for group in groups:
            for action in ("read", "update"):
                access.grant_record_access(
                    actor=actor, table_key=LIBRARY_TABLE, record_id=library.pk, action=action, group_id=group
                )
        return _library_info(library, writable=True)

    @service_method(read_only=True, since="0.1.0")
    def library(self, *, actor: Any) -> FoodLibraryInfo:
        """The clinic's food library.

        Autorização: leitura da biblioteca.
        Erros: NotFound sem biblioteca legível (ou sem configuração).
        Efeitos: nenhum.
        """
        library = _library(actor)
        return _library_info(library, writable=_writable(actor, library))

    @service_method(read_only=True, since="0.1.0")
    def is_set_up(self, *, actor: Any) -> bool:
        """Whether the organization has its food library (for the clinic setup list).

        Autorização: qualquer membro com a app ativa; não revela nada além do sim ou não.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        return FoodLibrary.objects.filter(is_default=True).exists()

    @service_method(read_only=True, since="0.4.0")
    def access_groups(self, *, actor: Any) -> tuple[UUID, ...]:
        """The groups that search and register foods: the ones the library is shared with (#105).

        Autorização: a capacidade ``access.manage``.
        Erros: Forbidden; NotFound sem biblioteca configurada ou ilegível para o ator.
        Efeitos: nenhum.
        """
        from skeleton.service_api.access import AccessService

        common.require_access_manager(actor)
        grants = AccessService().record_grants(actor=actor, table_key=LIBRARY_TABLE, record_id=_default_library_id())
        return tuple(sorted({grant.group_id for grant in grants if grant.group_id is not None}))

    @service_method(read_only=False, since="0.4.0")
    def set_access_groups(
        self, *, actor: Any, group_ids: tuple[UUID, ...], expected_group_ids: tuple[UUID, ...]
    ) -> tuple[UUID, ...]:
        """Share the library with exactly these groups; a group left out loses the access (#105).

        Autorização: a capacidade ``access.manage``.
        Erros: Forbidden; NotFound sem biblioteca configurada ou ilegível para o ator; InvalidInput para
        mais de 20 grupos ou grupo de outra organização; Conflict("stale_revision") quando os grupos
        mudaram desde ``expected_group_ids``.
        Efeitos: concede leitura e alteração aos grupos novos e revoga as dos retirados, na transação do
        chamador e com auditoria. Repetir não muda nada.
        """
        from skeleton.service_api.access import AccessService

        wanted = set(common.group_ids(group_ids, "group_ids"))
        expected = set(common.group_ids(expected_group_ids, "expected_group_ids"))
        common.require_access_manager(actor)
        library_id = _default_library_id(lock=True)
        current = set(self.access_groups(actor=actor))
        if current != expected:
            raise Conflict("stale_revision")
        access = AccessService()
        for groups, change in ((wanted, access.grant_record_access), (current - wanted, access.revoke_record_access)):
            for group in sorted(groups):
                for action in ("read", "update"):
                    change(actor=actor, table_key=LIBRARY_TABLE, record_id=library_id, action=action, group_id=group)
        return tuple(sorted(wanted))

    @service_method(read_only=True, since="0.4.0")
    def library_tabs(self, *, actor: Any) -> tuple[LibraryTabInfo, ...]:
        """The one row of tabs of the nutrition area (#105): "Alimentos" and "Receitas" of the library, and the
        screens other active apps registered (``register_library_tab``), by order.

        Autorização: as abas da biblioteca só para quem a lê; as outras pelo ``visible`` de cada app.
        Erros: nenhum além do contrato.
        Efeitos: nenhum. Cada tela autoriza de novo.
        """
        from skeleton.service_api.applications import ApplicationService

        try:
            _library(actor)
            reads = True
        except NotFound:
            reads = False
        found = []
        apps = ApplicationService()
        for tab in _library_tabs.values():
            owner = tab.code.split(".", 1)[0]
            if owner == APP_LABEL:
                shown = reads
            elif not apps.is_enabled(actor=actor, app_id=owner):
                shown = False
            else:
                shown = tab.visible is None or bool(tab.visible(actor=actor))
            if shown:
                found.append(LibraryTabInfo(tab.code, str(tab.label), tab.url_name, tab.order, tab.icon))
        return tuple(sorted(found, key=lambda item: (item.order, item.code)))

    # ------------------------------------------------------------------ reference tables

    @service_method(read_only=True, since="0.1.0")
    def sources(self, *, actor: Any, include_old: bool = False) -> tuple[FoodSourceInfo, ...]:
        """The loaded composition tables: the current version of each, or every version.

        Autorização: leitura da biblioteca.
        Erros: NotFound sem biblioteca legível.
        Efeitos: nenhum.
        """
        _library(actor)
        rows = FoodSource.objects.all() if include_old else FoodSource.objects.filter(is_current=True)
        return tuple(_source_info(row) for row in rows.order_by("code", "-loaded_at"))

    @service_method(read_only=True, since="0.1.0")
    def has_current_table(self, *, actor: Any) -> bool:
        """Whether some composition table is loaded (the "load the food table" setup step).

        Autorização: qualquer membro com a app ativa: a tabela é global e pública.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        return FoodSource.objects.filter(is_current=True).exists()

    @service_method(read_only=True, since="0.1.0")
    def groups(self, *, actor: Any) -> tuple[FoodGroupInfo, ...]:
        """The substitution groups of the current catalog version.

        Autorização: leitura da biblioteca.
        Erros: NotFound sem biblioteca legível.
        Efeitos: nenhum.
        """
        _library(actor)
        rows = FoodGroup.objects.filter(is_current=True).order_by("name", "code")
        return tuple(FoodGroupInfo(row.code, row.name, row.exchange_basis_kcal, row.catalog_version) for row in rows)

    # ------------------------------------------------------------------ search and vectors

    @service_method(read_only=True, since="0.1.0")
    def search(
        self,
        *,
        actor: Any,
        query: str,
        sources: tuple[str, ...] | None = None,
        group: str | None = None,
        include_own: bool = True,
        limit: int = 50,
    ) -> tuple[FoodHit, ...]:
        """Foods whose name has all the words, by the text search of the core (without accents, tolerant to a
        typo): first the names that start with the words, then the clinic's own ones. An empty ``query`` lists them.

        ``sources`` limits the global tables by code (``taco``, ``pof``; current versions only);
        ``include_own`` adds the clinic's active foods and its active recipes with ingredients.
        Autorização: leitura da biblioteca; alimentos próprios só os legíveis.
        Erros: NotFound sem biblioteca legível; InvalidInput para busca de um caractere ou
        acima de 100, tabela desconhecida, grupo inválido ou limite fora de 1 a 50.
        Efeitos: nenhum.
        """
        from .services import current_sources, global_foods, matching, search_term

        _library(actor)
        term = search_term(query)
        if type(limit) is not int or not 1 <= limit <= 50:
            raise InvalidInput({"limit": [gettext("Use um limite de 1 a 50.")]})
        if sources is not None and (
            not isinstance(sources, tuple) or any(code not in SourceCode.values for code in sources)
        ):
            raise InvalidInput({"sources": [gettext("Tabela desconhecida.")]})
        if group is not None and (not isinstance(group, str) or len(group) > 40):
            raise InvalidInput({"group": [gettext("Grupo inválido.")]})
        hits: list[FoodHit] = []
        if include_own:
            own = _readable_custom(actor).filter(is_active=True)
            if group:
                own = own.filter(group_code=group)
            for row in matching(own, term, limit, ("name", "brand")):
                vector = read_vector(row.nutrients)
                hits.append(
                    FoodHit(
                        str(FoodRef("c", row.pk)),
                        row.name,
                        CUSTOM_SOURCE,
                        _custom_version(row),
                        row.group_code,
                        vector.get("energy_kcal"),
                        True,
                    )
                )
            recipes = _readable_recipes(actor).filter(is_active=True).exclude(nutrients={})
            if group:
                recipes = recipes.filter(group_code=group)
            for row in matching(recipes, term, limit):
                hits.append(
                    FoodHit(
                        str(FoodRef("r", row.pk)),
                        row.name,
                        CUSTOM_SOURCE,
                        _recipe_version(row),
                        row.group_code,
                        read_vector(row.nutrients).get("energy_kcal"),
                        True,
                    )
                )
        rows = global_foods(current_sources(sources))
        if group:
            rows = rows.filter(group_code=group)
        for row in matching(rows, term, limit):
            hits.append(
                FoodHit(
                    str(FoodRef("g", row.pk)),
                    row.name,
                    row.source.code,
                    row.source.version,
                    row.group_code,
                    read_vector(row.nutrients).get("energy_kcal"),
                    False,
                )
            )
        words = fold(term).split()

        def rank(hit: FoodHit) -> tuple[Any, ...]:
            name = fold(hit.name)
            close = not all(word in name for word in words)  # a typo or an inflection comes last
            return (close, not name.startswith(" ".join(words)), not hit.own, name, hit.ref)

        hits.sort(key=rank)
        return tuple(hits[:limit])

    @service_method(read_only=True, since="0.1.0")
    def food_vectors(self, *, actor: Any, refs: tuple[str, ...], skip_missing: bool = False) -> tuple[FoodVector, ...]:
        """The vectors of the foods, in the order of ``refs`` (repeated refs once), to photograph in an item.

        One query per kind of reference and one per kind of measure, whatever the number of refs. With
        ``skip_missing`` a reference that no longer opens is left out instead of refusing them all.
        Autorização: leitura da biblioteca; alimentos próprios e receitas só os legíveis (inativos
        também: um item antigo continua reproduzível). Uma receita (``r:``) vem com os nutrientes
        por 100 g da receita pronta e a medida "Porção da receita".
        Erros: NotFound sem biblioteca legível ou com uma referência inexistente, de outra
        organização ou ilegível; InvalidInput para referência malformada ou mais de 200.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        _library(actor)
        wanted = _refs(refs)
        global_ids = [ref.sysid for ref in wanted if ref.is_global]
        own_ids = [ref.sysid for ref in wanted if ref.kind == "c"]
        recipe_ids = [ref.sysid for ref in wanted if ref.is_recipe]
        foods = (
            {row.pk: row for row in Food.objects.filter(pk__in=global_ids).select_related("source")}
            if global_ids
            else {}
        )
        own = {row.pk: row for row in _readable_custom(actor).filter(pk__in=own_ids)} if own_ids else {}
        recipes = {row.pk: row for row in _readable_recipes(actor).filter(pk__in=recipe_ids)} if recipe_ids else {}
        if len(foods) != len(global_ids) or len(own) != len(own_ids) or len(recipes) != len(recipe_ids):
            if not skip_missing:
                raise NotFound()
            found = foods.keys() | own.keys() | recipes.keys()
            wanted = [ref for ref in wanted if ref.sysid in found]
        measures: dict[str, list[MeasureInfo]] = {str(ref): [] for ref in wanted}
        if global_ids:
            for row in HouseholdMeasure.objects.filter(food_id__in=global_ids).order_by("grams", "label"):
                ref = str(FoodRef("g", row.food_id))
                measures[ref].append(MeasureInfo(row.pk, ref, row.label, row.grams, False))
        for row in own.values():
            if row.serving_grams is not None:
                ref = str(FoodRef("c", row.pk))
                label = row.serving_label or gettext("Porção")
                measures[ref].append(MeasureInfo(None, ref, label, row.serving_grams, True))
        for row in recipes.values():
            if row.serving_grams is not None:
                ref = str(FoodRef("r", row.pk))
                measures[ref].append(MeasureInfo(None, ref, gettext("Porção da receita"), row.serving_grams, True))
        mine = authorized_queryset(CustomMeasure, user=actor, action="read").filter(food_ref__in=list(measures))
        for row in mine.order_by("grams", "label"):
            measures[row.food_ref].append(MeasureInfo(row.pk, row.food_ref, row.label, row.grams, True, row.revision))
        result = []
        for ref in wanted:
            text = str(ref)
            if ref.is_global:
                row = foods[ref.sysid]
                result.append(
                    FoodVector(
                        text,
                        row.name,
                        row.source.code,
                        row.source.version,
                        row.group_code,
                        row.edible_fraction,
                        _vector(row.nutrients),
                        tuple(measures[text]),
                    )
                )
            elif ref.is_recipe:
                row = recipes[ref.sysid]
                result.append(
                    FoodVector(
                        text,
                        row.name,
                        CUSTOM_SOURCE,
                        _recipe_version(row),
                        row.group_code,
                        None,
                        _vector(row.nutrients),
                        tuple(measures[text]),
                    )
                )
            else:
                row = own[ref.sysid]
                result.append(
                    FoodVector(
                        text,
                        row.name,
                        CUSTOM_SOURCE,
                        _custom_version(row),
                        row.group_code,
                        None,
                        _vector(row.nutrients),
                        tuple(measures[text]),
                    )
                )
        return tuple(result)

    @service_method(read_only=True, since="0.1.0")
    def measures(self, *, actor: Any, ref: str) -> tuple[MeasureInfo, ...]:
        """The household measures of one food: the table's, the label's serving and the clinic's.

        Autorização: leitura da biblioteca e do alimento.
        Erros: NotFound para alimento inexistente, de outra organização ou ilegível; InvalidInput
        para referência malformada.
        Efeitos: nenhum.
        """
        (vector,) = self.food_vectors(actor=actor, refs=(str(_ref(ref)),))
        return vector.measures

    # ------------------------------------------------------------------ clinic's own foods

    @service_method(read_only=True, since="0.1.0")
    def custom_foods(self, *, actor: Any, include_inactive: bool = False) -> tuple[CustomFoodInfo, ...]:
        """The clinic's own foods and labels, by name (the first 500).

        Autorização: leitura da biblioteca e de cada alimento.
        Erros: NotFound sem biblioteca legível.
        Efeitos: nenhum.
        """
        _library(actor)
        rows = _readable_custom(actor)
        if not include_inactive:
            rows = rows.filter(is_active=True)
        return tuple(_custom_info(row) for row in rows.order_by("search_text", "sysid")[:500])

    @service_method(read_only=True, since="0.1.0")
    def custom_food(self, *, actor: Any, food_id: UUID) -> CustomFoodInfo:
        """One food of the clinic.

        Autorização: leitura do alimento (derivada da biblioteca).
        Erros: NotFound para alimento inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        return _custom_info(common.row(actor, CustomFood, food_id, field="food_id", write=False))

    @service_method(read_only=False, since="0.1.0")
    def create_custom_food(
        self, *, actor: Any, data: CustomFoodInput, idempotency_key: str | None = None
    ) -> CustomFoodInfo:
        """Register a food of the clinic (manual, or a label already converted to 100 g).

        Autorização: alteração na biblioteca.
        Erros: NotFound sem biblioteca legível; Forbidden se só lê; InvalidInput com o campo
        (``nutrients.<código>`` para o nutriente) para nome vazio, grupo desconhecido, rótulo sem
        porção, energia ausente ou valor negativo, malformado ou acima do possível.
        Efeitos: grava o alimento; a mesma chave do mesmo ator devolve o já criado.
        """
        from skeleton.access.policies import require_parent_action

        from .services import clean_custom_food

        if not isinstance(data, CustomFoodInput):
            raise InvalidInput({"data": [gettext("Use CustomFoodInput.")]})
        values = clean_custom_food(data)
        library = _library(actor, write=True)
        require_parent_action(CustomFood, library, user=actor, action="create")
        row = CustomFood(organization_id=library.organization_id, library=library, **values)
        if idempotency_key is not None:
            row.sysid = common.deterministic_id("custom-food", actor, common.key(idempotency_key))
            existing = CustomFood.objects.filter(pk=row.sysid).first()
            if existing is not None:
                return _custom_info(existing)
        row.save()
        return _custom_info(row)

    @service_method(read_only=False, since="0.1.0")
    def update_custom_food(
        self, *, actor: Any, food_id: UUID, data: CustomFoodInput, expected_revision: int
    ) -> CustomFoodInfo:
        """Change a food of the clinic, with CAS. Items that photographed it keep the old values.

        Autorização: alteração no alimento (derivada da biblioteca).
        Erros: NotFound; Forbidden se só lê; InvalidInput como em ``create_custom_food``;
        Conflict("stale_revision") com a revisão desatualizada.
        Efeitos: grava só os campos que mudaram.
        """
        from .services import clean_custom_food

        if not isinstance(data, CustomFoodInput):
            raise InvalidInput({"data": [gettext("Use CustomFoodInput.")]})
        values = clean_custom_food(data)
        row = common.row(actor, CustomFood, food_id, field="food_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        common.apply_changes(row, values)
        return _custom_info(row)

    @service_method(read_only=False, since="0.1.0")
    def set_custom_food_active(
        self, *, actor: Any, food_id: UUID, active: bool, expected_revision: int
    ) -> CustomFoodInfo:
        """Deactivate (or reactivate) a food of the clinic: an inactive food leaves the search.

        Autorização: alteração no alimento.
        Erros: NotFound; Forbidden se só lê; InvalidInput para ``active`` que não é booleano;
        Conflict("stale_revision").
        Efeitos: grava ``is_active``.
        """
        if type(active) is not bool:
            raise InvalidInput({"active": [gettext("Use verdadeiro ou falso.")]})
        row = common.row(actor, CustomFood, food_id, field="food_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        common.apply_changes(row, {"is_active": active})
        return _custom_info(row)

    @service_method(read_only=False, since="0.1.0")
    def add_custom_measure(
        self, *, actor: Any, ref: str, label: str, grams: Decimal, idempotency_key: str | None = None
    ) -> MeasureInfo:
        """Add a household measure of the clinic to a global food or to one of its own.

        Autorização: alteração na biblioteca e leitura do alimento.
        Erros: NotFound sem biblioteca ou para alimento ilegível; Forbidden se só lê a biblioteca;
        InvalidInput para referência, rótulo ou gramas inválidos; Conflict("integrity_conflict") para
        rótulo repetido no mesmo alimento.
        Efeitos: grava a medida; a mesma chave do mesmo ator devolve a já criada.
        """
        from django.db import IntegrityError, transaction

        from skeleton.access.policies import require_parent_action

        from .services import grams as clean_grams
        from .services import text

        food = _ref(ref)
        clean_label = text(label, "label", limit=120, required=True)
        amount = clean_grams(grams, "grams")
        library = _library(actor, write=True)
        self.food_vectors(actor=actor, refs=(str(food),))
        require_parent_action(CustomMeasure, library, user=actor, action="create")
        row = CustomMeasure(
            organization_id=library.organization_id,
            library=library,
            food_ref=str(food),
            label=clean_label,
            grams=amount,
        )
        if idempotency_key is not None:
            row.sysid = common.deterministic_id("measure", actor, common.key(idempotency_key))
            existing = CustomMeasure.objects.filter(pk=row.sysid).first()
            if existing is not None:
                return MeasureInfo(
                    existing.pk, existing.food_ref, existing.label, existing.grams, True, existing.revision
                )
        try:
            with transaction.atomic():
                row.save()
        except IntegrityError:
            raise Conflict("integrity_conflict") from None
        return MeasureInfo(row.pk, row.food_ref, row.label, row.grams, True, row.revision)

    @service_method(read_only=False, since="0.1.0")
    def remove_custom_measure(self, *, actor: Any, measure_id: UUID, expected_revision: int) -> None:
        """Remove a household measure of the clinic (logical delete; items keep the grams they stored).

        Autorização: alteração na medida (derivada da biblioteca).
        Erros: NotFound; Forbidden se só lê; Conflict("stale_revision").
        Efeitos: exclusão lógica da medida.
        """
        row = common.row(
            actor, CustomMeasure, as_uuid(measure_id, field="measure_id"), field="measure_id", write=True, lock=True
        )
        common.check_revision(row, expected_revision)
        row.delete()

    # ------------------------------------------------------------------ recipes (RF-21, #91)

    @service_method(read_only=True, since="0.2.0")
    def recipes(self, *, actor: Any, include_inactive: bool = False) -> tuple[RecipeInfo, ...]:
        """The clinic's recipes with their ingredients and totals, by name (the first 500).

        Autorização: leitura da biblioteca e de cada receita.
        Erros: NotFound sem biblioteca legível.
        Efeitos: nenhum. Duas consultas, qualquer que seja o número de receitas.
        """
        _library(actor)
        rows = _readable_recipes(actor)
        if not include_inactive:
            rows = rows.filter(is_active=True)
        rows = list(rows.order_by("search_text", "sysid")[:500])
        items = _recipe_items(actor, [row.pk for row in rows])
        return tuple(_recipe_info(row, items[row.pk]) for row in rows)

    @service_method(read_only=True, since="0.2.0")
    def recipe(self, *, actor: Any, recipe_id: UUID) -> RecipeInfo:
        """One recipe with its ingredients, the totals, the serving and the values per 100 g.

        Autorização: leitura da receita (derivada da biblioteca).
        Erros: NotFound para receita inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        row = common.row(actor, Recipe, recipe_id, field="recipe_id", write=False)
        return _recipe_info(row, _recipe_items(actor, [row.pk])[row.pk])

    @service_method(read_only=False, since="0.2.0")
    def create_recipe(self, *, actor: Any, data: RecipeInput, idempotency_key: str | None = None) -> RecipeInfo:
        """Register a recipe of the clinic, still without ingredients.

        Autorização: alteração na biblioteca.
        Erros: NotFound sem biblioteca legível; Forbidden se só lê; InvalidInput com o campo para
        nome vazio, porções fora de 1 a 200, rendimento inválido, grupo desconhecido ou modo de
        preparo acima de 5.000 caracteres.
        Efeitos: grava a receita; a mesma chave do mesmo ator devolve a já criada.
        """
        from skeleton.access.policies import require_parent_action

        values = _clean_recipe(data)
        library = _library(actor, write=True)
        require_parent_action(Recipe, library, user=actor, action="create")
        row = Recipe(organization_id=library.organization_id, library=library, **values)
        if idempotency_key is not None:
            row.sysid = common.deterministic_id("recipe", actor, common.key(idempotency_key))
            existing = Recipe.objects.filter(pk=row.sysid).first()
            if existing is not None:
                return self.recipe(actor=actor, recipe_id=existing.pk)
        row.save()
        return _recipe_info(row, ())

    @service_method(read_only=False, since="0.2.0")
    def update_recipe(self, *, actor: Any, recipe_id: UUID, data: RecipeInput, expected_revision: int) -> RecipeInfo:
        """Change a recipe, with CAS; the vector per 100 g is recalculated. Plan items keep their photograph.

        Autorização: alteração na receita.
        Erros: NotFound; Forbidden se só lê; InvalidInput como em ``create_recipe``, e para um
        rendimento que deixa a receita com mais de 100 g por 100 g; Conflict("stale_revision").
        Efeitos: grava só o que mudou.
        """
        values = _clean_recipe(data)
        row = common.row(actor, Recipe, recipe_id, field="recipe_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        return _refresh_recipe(actor, row, values)

    @service_method(read_only=False, since="0.2.0")
    def set_recipe_active(self, *, actor: Any, recipe_id: UUID, active: bool, expected_revision: int) -> RecipeInfo:
        """Deactivate (or reactivate) a recipe: an inactive recipe leaves the search.

        Autorização: alteração na receita.
        Erros: NotFound; Forbidden se só lê; InvalidInput para ``active`` que não é booleano;
        Conflict("stale_revision").
        Efeitos: grava ``is_active``.
        """
        if type(active) is not bool:
            raise InvalidInput({"active": [gettext("Use verdadeiro ou falso.")]})
        row = common.row(actor, Recipe, recipe_id, field="recipe_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        common.apply_changes(row, {"is_active": active})
        return self.recipe(actor=actor, recipe_id=row.pk)

    @service_method(read_only=False, since="0.2.0")
    def add_recipe_item(
        self, *, actor: Any, recipe_id: UUID, ref: str, grams: Decimal, expected_revision: int
    ) -> RecipeInfo:
        """Add an ingredient (a table food or one of the clinic's) with the photograph of its vector.

        Autorização: alteração na receita e leitura do alimento.
        Erros: NotFound para receita ou alimento ilegível; Forbidden se só lê; InvalidInput para
        referência malformada, uma receita como ingrediente, gramas inválidos ou mais de 60
        ingredientes; Conflict("stale_revision").
        Efeitos: grava o ingrediente e recalcula a receita (uma revisão nova).
        """
        from skeleton.access.policies import require_parent_action

        from .services import grams as clean_grams

        food = _ref(ref)
        if food.is_recipe:
            raise InvalidInput({"ref": [gettext("Uma receita não entra como ingrediente de outra.")]})
        amount = clean_grams(grams, "grams")
        row = common.row(actor, Recipe, recipe_id, field="recipe_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        (vector,) = self.food_vectors(actor=actor, refs=(str(food),))
        current = _recipe_items(actor, [row.pk])[row.pk]
        if len(current) >= MAX_RECIPE_ITEMS:
            raise InvalidInput({"ref": [gettext("Uma receita tem até 60 ingredientes.")]})
        require_parent_action(RecipeItem, row, user=actor, action="create")
        RecipeItem(
            organization_id=row.organization_id,
            recipe=row,
            food_ref=vector.ref,
            food_name=vector.name[:300],
            nutrients={code: str(value) for code, value in vector.nutrients},
            grams=amount,
            position=max((item.position for item in current), default=0) + 1,
        ).save()
        return _refresh_recipe(actor, row)

    @service_method(read_only=False, since="0.4.0")
    def set_recipe_quantities(
        self, *, actor: Any, recipe_id: UUID, grams: tuple[tuple[UUID, Decimal], ...], expected_revision: int
    ) -> RecipeInfo:
        """Change the grams of the ingredients given as ``(item_id, grams)`` and recalculate the recipe once (#105).
        The photograph of each food stays.

        Autorização: alteração na receita.
        Erros: NotFound para receita ou ingrediente ilegível ou de outra receita; Forbidden se só lê;
        InvalidInput com o campo ``grams.<item_id>`` para gramas inválidos; Conflict("stale_revision").
        Efeitos: grava os gramas que mudaram e, havendo algum, uma revisão nova da receita.
        """
        from .services import grams as clean_grams

        if not isinstance(grams, tuple) or len(grams) > MAX_RECIPE_ITEMS:
            raise InvalidInput({"grams": [gettext("Uma receita tem até 60 ingredientes.")]})
        wanted = {as_uuid(item, field="item_id"): clean_grams(value, f"grams.{item}") for item, value in grams}
        row = common.row(actor, Recipe, recipe_id, field="recipe_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        items = {item.pk: item for item in _writable_items(actor).filter(recipe_id=row.pk, pk__in=list(wanted))}
        if len(items) != len(wanted):
            raise NotFound()
        changed = [common.apply_changes(items[pk], {"grams": amount}) for pk, amount in wanted.items()]
        return _refresh_recipe(actor, row) if any(changed) else self.recipe(actor=actor, recipe_id=row.pk)

    @service_method(read_only=False, since="0.2.0")
    def remove_recipe_item(self, *, actor: Any, recipe_id: UUID, item_id: UUID, expected_revision: int) -> RecipeInfo:
        """Remove an ingredient (logical delete) and recalculate the recipe.

        Autorização: alteração na receita.
        Erros: NotFound para receita ou ingrediente ilegível ou de outra receita; Forbidden se só
        lê; Conflict("stale_revision") com a revisão da receita desatualizada.
        Efeitos: exclusão lógica do ingrediente; uma revisão nova da receita.
        """
        row = common.row(actor, Recipe, recipe_id, field="recipe_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        item = common.row(actor, RecipeItem, item_id, field="item_id", write=True)
        if item.recipe_id != row.pk:
            raise NotFound()
        item.delete()
        return _refresh_recipe(actor, row)


MAX_RECIPE_ITEMS = 60


def _clean_recipe(data: object) -> dict[str, Any]:
    from .services import grams as clean_grams
    from .services import group_code, text

    if not isinstance(data, RecipeInput):
        raise InvalidInput({"data": [gettext("Use RecipeInput.")]})
    name = text(data.name, "name", limit=200, required=True)
    if type(data.servings) is not int or not 1 <= data.servings <= 200:
        raise InvalidInput({"servings": [gettext("Use de 1 a 200 porções.")]})
    if not isinstance(data.instructions, str) or len(data.instructions) > 5000:
        raise InvalidInput({"instructions": [gettext("Use até 5.000 caracteres.")]})
    return {
        "name": name,
        "servings": data.servings,
        "yield_grams": None if data.yield_grams is None else clean_grams(data.yield_grams, "yield_grams"),
        "instructions": data.instructions.strip(),
        "group_code": group_code(data.group_code),
        "search_text": fold(name)[:320],
    }
