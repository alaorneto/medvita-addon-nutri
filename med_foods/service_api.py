"""Service API of the food app: the only module other apps may import (docs/service-api.md).

Every method reads the clinic's library first: without reading it, the actor gets ``NotFound``
(default deny), also for the global tables. Global foods are referenced as ``g:<sysid>`` and the
clinic's own as ``c:<sysid>``; a reference of another organization answers like an unknown one.
"""

from __future__ import annotations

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
    fold,
    nutrients,
    parse_ref,
    per_100g,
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
    SourceCode,
)
from .nutrients import read_vector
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
    "MeasureInfo",
]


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
        """Foods whose name starts with the words (first) or contains all of them, without accents.

        ``sources`` limits the global tables by code (``taco``, ``pof``; current versions only);
        ``include_own`` adds the clinic's active foods.
        Autorização: leitura da biblioteca; alimentos próprios só os legíveis.
        Erros: NotFound sem biblioteca legível; InvalidInput para busca acima de 100 caracteres,
        tabela desconhecida, grupo inválido ou limite fora de 1 a 50.
        Efeitos: nenhum.
        """
        from .services import current_sources, global_foods, matching, search_words

        _library(actor)
        words = search_words(query)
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
            for row in matching(own, words, limit):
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
        rows = global_foods(current_sources(sources))
        if group:
            rows = rows.filter(group_code=group)
        for row in matching(rows, words, limit):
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
        starts = " ".join(words)
        hits.sort(key=lambda hit: (not fold(hit.name).startswith(starts), not hit.own, fold(hit.name), hit.ref))
        return tuple(hits[:limit])

    @service_method(read_only=True, since="0.1.0")
    def food_vectors(self, *, actor: Any, refs: tuple[str, ...]) -> tuple[FoodVector, ...]:
        """The vectors of the foods, in the order of ``refs`` (repeated refs once), to photograph in an item.

        One query per kind of reference and one per kind of measure, whatever the number of refs.
        Autorização: leitura da biblioteca; alimentos próprios só os legíveis (inativos também:
        um item antigo continua reproduzível).
        Erros: NotFound sem biblioteca legível ou com uma referência inexistente, de outra
        organização ou ilegível; InvalidInput para referência malformada ou mais de 200.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        _library(actor)
        wanted = _refs(refs)
        global_ids = [ref.sysid for ref in wanted if ref.is_global]
        own_ids = [ref.sysid for ref in wanted if not ref.is_global]
        foods = (
            {row.pk: row for row in Food.objects.filter(pk__in=global_ids).select_related("source")}
            if global_ids
            else {}
        )
        own = {row.pk: row for row in _readable_custom(actor).filter(pk__in=own_ids)} if own_ids else {}
        if len(foods) != len(global_ids) or len(own) != len(own_ids):
            raise NotFound()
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
