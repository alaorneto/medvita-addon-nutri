"""Service API of the clinical nutrition app: the only module other apps may import (docs/service-api.md).

Every clinical method goes through ``policies.py``: the workspace **and** the patient's chart, read
by the records service. A chart the actor does not read answers ``NotFound``; one the actor only
reads answers ``Forbidden("chart_read_only")`` on writes.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.utils.translation import gettext

from skeleton.service_api import (
    Conflict,
    Forbidden,
    InvalidInput,
    NotFound,
    ServiceAPI,
    as_uuid,
    request_memo,
    service_method,
)

from . import common, policies
from .calc.periodization import PhaseTargets
from .council import CouncilScope, council_scope, ingredient_catalog
from .models import (
    DietaryPattern,
    NutritionistScopeSelection,
    NutritionProfile,
    NutritionWorkspace,
    ReferenceValidation,
    Restriction,
    ScopeCatalogItem,
    ScopeCustomItem,
    ValidationKind,
)
from .registration import WORKSPACE_TABLE

APP_LABEL = "med_nutrition"
TEXT_LIMIT = 2000

__all__ = [
    "DoseAlertInfo",
    "IngredientInfo",
    "PrescriptionHeader",
    "PrescriptionInfo",
    "PrescriptionItemInfo",
    "PrescriptionItemInput",
    "PrescriptionService",
    "PrescriptionTemplateInfo",
    "ProductInfo",
    "ProductInput",
    "ProductService",
    "MealInfo",
    "MealTotalsInfo",
    "PlanAlertInfo",
    "PlanHeader",
    "PlanInfo",
    "PlanItemInfo",
    "PlanItemInput",
    "PlanService",
    "ShoppingGroupInfo",
    "ShoppingLineInfo",
    "ShoppingListInfo",
    "PlanTotalsInfo",
    "PortalMealInfo",
    "PortalPlanInfo",
    "PortalPlanItemInfo",
    "PortalPlanSummary",
    "PortalShoppingInfo",
    "SourceChangeItem",
    "SourceChangeReport",
    "SubstituteInfo",
    "SubstituteOption",
    "TemplateInfo",
    "TemplateService",
    "DriComparisonInfo",
    "SurveyHeader",
    "SurveyInfo",
    "SurveyItemInfo",
    "SurveyItemInput",
    "SurveyService",
    "EnergyInfo",
    "EnergyOption",
    "EnergyPreview",
    "PregnancyInfo",
    "PregnancyInput",
    "PregnancyService",
    "PregnancyWeighing",
    "AssessmentHeader",
    "AssessmentInfo",
    "AssessmentService",
    "BioimpedanceImport",
    "BioimpedanceRefusal",
    "CompositionInfo",
    "CouncilScope",
    "FinalizeResult",
    "GrowthInfo",
    "GrowthPoint",
    "PreviousAssessment",
    "PreviousMeasure",
    "AssessmentPreview",
    "ProtocolOption",
    "NutritionService",
    "ProfileInfo",
    "ProfileInput",
    "ScopeItemInfo",
    "ScopeItemInput",
    "ScopeVersion",
    "ValidationInfo",
    "ValidationItemInfo",
    "ValidationStatus",
    "WorkspaceInfo",
    "PhotoInfo",
    "PhotoService",
    "PeriodizationInfo",
    "PeriodizationService",
    "PhaseInfo",
    "PhaseInput",
    "PhaseTargets",
]


@dataclass(frozen=True, slots=True)
class WorkspaceInfo:
    sysid: UUID
    name: str
    is_default: bool
    revision: int
    writable: bool


@dataclass(frozen=True, slots=True)
class ProfileInput:
    """The nutrition profile a professional fills in; allergies stay in the chart's list (``RecordsService.allergies``)."""

    dietary_pattern: str = DietaryPattern.OMNIVORE
    restrictions: tuple[str, ...] = ()
    intolerances: str = ""
    preferences: str = ""
    goal: str = ""
    target_weight_kg: Decimal | None = None


@dataclass(frozen=True, slots=True)
class ProfileInfo:
    sysid: UUID
    chart_id: UUID
    patient_id: UUID
    dietary_pattern: str
    restrictions: tuple[str, ...]
    intolerances: str
    preferences: str
    goal: str
    last_entry_at: datetime
    revision: int
    target_weight_kg: Decimal | None = None


@dataclass(frozen=True, slots=True)
class ScopeItemInfo:
    """An item of the list: the package's, or one of the organization's (``custom``, #89, with its own fields)."""

    kind: str
    code: str
    label: str
    group: str
    reference: str
    enabled: bool
    custom: bool = False
    sysid: UUID | None = None
    category: str = ""
    unit: str = ""
    daily_min: Decimal | None = None
    daily_max: Decimal | None = None
    is_active: bool = True
    revision: int = 0


@dataclass(frozen=True, slots=True)
class ScopeItemInput:
    """An item the organization adds to the list (#89): a supplement category, an ingredient or a phytotherapic.

    ``category`` and ``unit`` are for an ingredient or phytotherapic; ``daily_min``/``daily_max`` are an
    optional daily range in that unit.
    """

    kind: str
    label: str
    group: str = ""
    reference: str = ""
    category: str = ""
    unit: str = ""
    daily_min: Decimal | None = None
    daily_max: Decimal | None = None


@dataclass(frozen=True, slots=True)
class ScopeVersion:
    """The organization's selection as it stands: ``token`` changes on every change (CAS of the selection page and
    the snapshot of prescriptions and orders); ``decided_by_council_label`` and ``decided_at`` are of the last change."""

    token: str
    enabled_count: int
    decided_by_council_label: str
    decided_at: datetime | None


@dataclass(frozen=True, slots=True)
class ValidationInfo:
    """Who of the organization validated one version of a formula or reference data, and when."""

    sysid: UUID
    kind: str
    code: str
    version: str
    validated_by_name: str
    validated_by_council_label: str
    validated_at: datetime
    note: str
    revision: int


@dataclass(frozen=True, slots=True)
class ValidationItemInfo:
    """An item that can be validated, with its live validation (``None``: "Não validado pela clínica")."""

    kind: str
    code: str
    version: str
    fingerprint: str
    label: str
    group: str
    citation: str
    validation: ValidationInfo | None


@dataclass(frozen=True, slots=True)
class ValidationStatus:
    """The live validations of the organization, by ``(kind, code, version)``; a missing key is not validated."""

    validations: tuple[tuple[tuple[str, str, str], ValidationInfo], ...]

    def get(self, kind: str, code: str, version: object) -> ValidationInfo | None:
        return dict(self.validations).get((kind, code, str(version)))


def _validation_info(row: ReferenceValidation) -> ValidationInfo:
    return ValidationInfo(
        row.pk,
        row.kind,
        row.code,
        row.version,
        row.validated_by_name,
        row.validated_by_council_label,
        row.validated_at,
        row.note,
        row.revision,
    )


def _workspace_info(row: NutritionWorkspace, *, writable: bool) -> WorkspaceInfo:
    return WorkspaceInfo(row.pk, row.name, row.is_default, row.revision, writable)


def _profile_info(row: NutritionProfile) -> ProfileInfo:
    return ProfileInfo(
        row.pk,
        row.chart_id,
        row.patient_id,
        row.dietary_pattern,
        tuple(row.restrictions),
        row.intolerances,
        row.preferences,
        row.goal,
        row.last_entry_at,
        row.revision,
        row.target_weight_kg,
    )


def _clean_profile(data: object) -> dict[str, Any]:
    if not isinstance(data, ProfileInput):
        raise InvalidInput({"data": [gettext("Use ProfileInput.")]})
    if data.dietary_pattern not in DietaryPattern.values:
        raise InvalidInput({"dietary_pattern": [gettext("Padrão alimentar desconhecido.")]})
    if not isinstance(data.restrictions, tuple) or any(code not in Restriction.values for code in data.restrictions):
        raise InvalidInput({"restrictions": [gettext("Restrição desconhecida.")]})
    values: dict[str, Any] = {
        "dietary_pattern": data.dietary_pattern,
        "restrictions": sorted(set(data.restrictions)),
    }
    for name in ("intolerances", "preferences", "goal"):
        text = getattr(data, name)
        if not isinstance(text, str) or len(text) > TEXT_LIMIT:
            raise InvalidInput({name: [gettext("Use até 2000 caracteres.")]})
        values[name] = text.strip()
    values["target_weight_kg"] = _clean_target_weight(data.target_weight_kg)
    return values


def _clean_target_weight(value: object) -> Decimal | None:
    """The weight the person wants to reach, in the range of a measured weight, with one decimal."""
    from .calc.anthropometry import MEASURES, MeasureError, check_measure

    if value in (None, ""):
        return None
    try:
        return check_measure("weight_kg", value).quantize(Decimal("0.1"))
    except MeasureError as error:
        if error.reason == "not_a_number":
            message = gettext("Use um número.")
        else:
            _label, _unit, low, high = MEASURES["weight_kg"]
            message = gettext("Use de %(low)s a %(high)s kg.") % {"low": low, "high": high}
        raise InvalidInput({"target_weight_kg": [message]}) from None


def _selection_rows(actor: Any) -> Any:
    return policies.workspace_queryset(NutritionistScopeSelection, actor=actor, action="read")


def _scope_version(rows: list[NutritionistScopeSelection]) -> ScopeVersion:
    state = sorted((row.kind, row.item_code, row.enabled, row.revision) for row in rows)
    token = hashlib.sha256(repr(state).encode()).hexdigest()[:16]
    last = max(rows, key=lambda row: (row.decided_at, row.revision), default=None)
    return ScopeVersion(
        token,
        sum(1 for row in rows if row.enabled),
        last.decided_by_council_label if last else "",
        last.decided_at if last else None,
    )


def _custom_info(row: ScopeCustomItem, enabled: bool) -> ScopeItemInfo:
    return ScopeItemInfo(
        row.kind,
        row.code,
        row.label,
        row.group,
        row.reference,
        enabled,
        True,
        row.pk,
        row.category,
        row.unit,
        row.daily_min,
        row.daily_max,
        row.is_active,
        row.revision,
    )


def _slug(text: str) -> str:
    import re
    import unicodedata

    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", folded).strip("_")[:50] or "item"


def _range_value(value: object, field: str) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value).replace(",", "."))
    except ArithmeticError:
        raise InvalidInput({field: [gettext("Use um número maior que zero.")]}) from None
    if not number.is_finite() or number <= 0 or number >= Decimal("1e10") or number.as_tuple().exponent < -4:
        raise InvalidInput({field: [gettext("Use um número maior que zero, com até 4 casas.")]})
    return number


def _clean_custom_item(data: object, *, actor: Any) -> dict[str, Any]:
    from .calc.supplements import UNITS
    from .council import custom_categories
    from .models import CUSTOM_SCOPE_KINDS, ScopeKind

    if not isinstance(data, ScopeItemInput):
        raise InvalidInput({"data": [gettext("Use ScopeItemInput.")]})
    errors: dict[str, list[str]] = {}
    if data.kind not in CUSTOM_SCOPE_KINDS:
        errors["kind"] = [gettext("Escolha categoria, ingrediente ou fitoterápico.")]
    if not isinstance(data.label, str) or not 1 <= len(data.label.strip()) <= 200:
        errors["label"] = [gettext("Dê um nome (até 200 caracteres).")]
    for name, limit in (("group", 120), ("reference", 300)):
        value = getattr(data, name)
        if not isinstance(value, str) or len(value) > limit:
            errors[name] = [gettext("Use até %(limit)s caracteres.") % {"limit": limit}]
    values: dict[str, Any] = {"category": "", "unit": "", "daily_min": None, "daily_max": None}
    if data.kind in (ScopeKind.INGREDIENT, ScopeKind.PHYTOTHERAPIC):
        categories = _categories(actor) - {"injectable"} | {code for code, _label in custom_categories(actor=actor)}
        if data.category not in categories:
            errors["category"] = [gettext("Escolha a categoria.")]
        if data.unit not in UNITS:
            errors["unit"] = [gettext("Escolha a unidade.")]
        try:
            low = _range_value(data.daily_min, "daily_min")
            high = _range_value(data.daily_max, "daily_max")
        except InvalidInput as error:
            errors.update(error.errors)
            low = high = None
        if low is not None and high is not None and low > high:
            errors["daily_max"] = [gettext("O máximo diário deve ser maior que o mínimo.")]
        values = {"category": data.category, "unit": data.unit, "daily_min": low, "daily_max": high}
    elif data.category or data.unit or data.daily_min is not None or data.daily_max is not None:
        errors["kind"] = [gettext("Categoria não tem unidade nem faixa de dose.")]
    if errors:
        raise InvalidInput(errors)
    return {
        "kind": data.kind,
        "label": data.label.strip(),
        "group": data.group.strip(),
        "reference": data.reference.strip(),
        **values,
    }


def _default_workspace_id(*, lock: bool = False) -> UUID:
    """The clinic's workspace, for who manages its access (the caller checked it); the row lock orders two saves."""
    rows = NutritionWorkspace.objects.filter(is_default=True)
    found = (rows.select_for_update() if lock else rows).values_list("pk", flat=True).first()
    if found is None:
        raise NotFound()
    return found


class NutritionService(ServiceAPI):
    """The workspace, the patient's nutrition profile and what the nutritionist may use."""

    app_label = APP_LABEL

    # ------------------------------------------------------------------ workspace

    @service_method(read_only=False, since="0.1.0")
    def setup(self, *, actor: Any, member_group_ids: tuple[UUID, ...] = (), idempotency_key: str) -> WorkspaceInfo:
        """Create the clinic's clinical nutrition workspace and share it with groups.

        Autorização: a capacidade ``access.manage`` e ``create`` em med_nutrition.nutritionworkspace.
        Erros: Forbidden; InvalidInput para chave inválida ou mais de 20 grupos;
        Conflict("already_set_up") com um espaço criado por outra chave.
        Efeitos: cria o espaço (privado, dono o ator), dá ao papel ``member`` leitura e alteração da
        tabela e concede leitura e alteração aos grupos. A mesma chave do mesmo ator devolve o já criado.
        """
        from skeleton.access.policies import has_table_permission
        from skeleton.service_api.access import AccessService
        from skeleton.tenancy.context import current_context

        key = common.key(idempotency_key)
        groups = common.group_ids(member_group_ids, "member_group_ids")
        common.require_access_manager(actor)
        if not has_table_permission(NutritionWorkspace, user=actor, action="create"):
            raise Forbidden()
        sysid = common.deterministic_id("workspace", actor, key)
        existing = NutritionWorkspace.objects.filter(pk=sysid).first()
        if existing is not None:
            return _workspace_info(existing, writable=True)
        if NutritionWorkspace.objects.filter(is_default=True).exists():
            raise Conflict("already_set_up")
        row = NutritionWorkspace(
            sysid=sysid,
            organization_id=current_context().organization_id,
            owner_id=actor.pk,
            visibility=NutritionWorkspace.Visibility.PRIVATE,
            is_default=True,
            name=gettext("Nutrição clínica"),
        )
        row.save()
        access = AccessService()
        access.grant_member_table_access(actor=actor, table_key=WORKSPACE_TABLE, actions=("read", "update"))
        for group in groups:
            for action in ("read", "update"):
                access.grant_record_access(
                    actor=actor, table_key=WORKSPACE_TABLE, record_id=row.pk, action=action, group_id=group
                )
        return _workspace_info(row, writable=True)

    @service_method(read_only=True, since="0.4.0")
    def access_groups(self, *, actor: Any) -> tuple[UUID, ...]:
        """The groups that record nutrition: the ones the workspace is shared with (#104).

        Autorização: a capacidade ``access.manage``.
        Erros: Forbidden; NotFound sem espaço configurado ou ilegível para o ator.
        Efeitos: nenhum.
        """
        from skeleton.service_api.access import AccessService

        common.require_access_manager(actor)
        grants = AccessService().record_grants(
            actor=actor, table_key=WORKSPACE_TABLE, record_id=_default_workspace_id()
        )
        return tuple(sorted({grant.group_id for grant in grants if grant.group_id is not None}))

    @service_method(read_only=False, since="0.4.0")
    def set_access_groups(
        self, *, actor: Any, group_ids: tuple[UUID, ...], expected_group_ids: tuple[UUID, ...]
    ) -> tuple[UUID, ...]:
        """Share the workspace with exactly these groups; a group left out loses the access (#104).

        Autorização: a capacidade ``access.manage``.
        Erros: Forbidden; NotFound sem espaço configurado ou ilegível para o ator; InvalidInput para
        mais de 20 grupos ou grupo de outra organização; Conflict("stale_revision") quando os grupos
        mudaram desde ``expected_group_ids``.
        Efeitos: concede leitura e alteração aos grupos novos e revoga as dos retirados, na transação do
        chamador e com auditoria; o que eles já registraram não muda. Repetir não muda nada.
        """
        from skeleton.service_api.access import AccessService

        wanted = set(common.group_ids(group_ids, "group_ids"))
        expected = set(common.group_ids(expected_group_ids, "expected_group_ids"))
        common.require_access_manager(actor)
        workspace_id = _default_workspace_id(lock=True)
        current = set(self.access_groups(actor=actor))
        if current != expected:
            raise Conflict("stale_revision")
        access = AccessService()
        for groups, change in ((wanted, access.grant_record_access), (current - wanted, access.revoke_record_access)):
            for group in sorted(groups):
                for action in ("read", "update"):
                    change(
                        actor=actor,
                        table_key=WORKSPACE_TABLE,
                        record_id=workspace_id,
                        action=action,
                        group_id=group,
                    )
        return tuple(sorted(wanted))

    @service_method(read_only=True, since="0.1.0")
    def workspace(self, *, actor: Any) -> WorkspaceInfo:
        """The clinic's clinical nutrition workspace.

        Autorização: leitura do espaço.
        Erros: NotFound sem espaço legível (ou sem configuração).
        Efeitos: nenhum. Lido uma vez por requisição (``request_memo``).
        """

        def load() -> WorkspaceInfo:
            row = policies.workspace(actor)
            # The check of every other method (``policies.require_workspace``) is this same read (#112).
            request_memo("med_nutrition.workspace", "read", lambda: row.sysid)
            return _workspace_info(row, writable=policies.workspace_writable(actor, row))

        return request_memo("med_nutrition.workspace_info", "info", load)

    @service_method(read_only=True, since="0.2.0")
    def patient_status(self, *, actor: Any, patient_id: UUID) -> PatientNutritionStatus:
        """What the patient pages show of nutrition: the newest finalized assessments (at most five, newest
        first), the active pregnancy and the plan in force, in every chart of the patient the actor reads.

        One query per kind for all the charts, with filter and limit in the database: the cost does not
        grow with the charts or the history. A patient without a readable chart (of another organization,
        of an archive the actor does not read, or that does not exist) gets the empty status. The status is
        read once per request (``request_memo``, kept for this actor in this organization and kind of
        context only): the header highlight and the summary panel of the same request share it, and a
        record written in the request makes the next call read again.

        Autorização: leitura do espaço **e** de cada prontuário (os ilegíveis ficam de fora).
        Erros: NotFound sem espaço legível; InvalidInput para identificador inválido.
        Efeitos: nenhum; quem mostra o estado registra a leitura na trilha do prontuário.
        """
        patient = as_uuid(patient_id, field="patient_id")
        return request_memo("med_nutrition.patient_status", patient, lambda: _patient_status(actor, patient))

    @service_method(read_only=True, since="0.4.0")
    def pending_work(self, *, actor: Any) -> PendingWork:
        """What waits for the actor: their newest draft plans and assessments, and the finalized plans they wrote
        that end from today to seven days from now, on the clinic's clock, without a newer one in the chart.

        At most five of each kind. Three queries, whatever the charts.

        Autorização: alteração do espaço **e** leitura do prontuário nos rascunhos; leitura dos dois nos planos.
        Erros: NotFound sem espaço legível.
        Efeitos: nenhum. Não traz conteúdo clínico, só o código, o paciente e as datas.
        """
        from django.db.models import Exists, OuterRef

        from .models import Assessment, MealPlan

        policies.require_workspace(actor)
        drafts: list[DraftWork] = []
        for kind, model in (("plan", MealPlan), ("assessment", Assessment)):
            rows = policies.clinical_queryset(model, actor=actor, action="update").filter(
                author_id=actor.pk, status="draft"
            )
            drafts += [
                DraftWork(kind, row.pk, row.code, row.chart_id, row.patient_id, row.created_at)
                for row in rows.order_by("-created_at", "sysid")[:PENDING_LIMIT]
            ]
        today = common.today(actor)
        finals = policies.clinical_queryset(MealPlan, actor=actor, action="read").filter(status="final")
        ending = (
            finals.filter(author_id=actor.pk, ends_on__gte=today, ends_on__lte=today + timedelta(days=PLAN_ENDING_DAYS))
            .exclude(Exists(finals.filter(chart_id=OuterRef("chart_id"), created_at__gt=OuterRef("created_at"))))
            .order_by("ends_on", "sysid")[:PENDING_LIMIT]
        )
        return PendingWork(tuple(drafts), tuple(_plan_header(row) for row in ending))

    @service_method(read_only=True, since="0.1.0")
    def is_set_up(self, *, actor: Any) -> bool:
        """Whether the organization has its workspace (for the clinic setup list).

        Autorização: qualquer membro com a app ativa; não revela nada além do sim ou não.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        return NutritionWorkspace.objects.filter(is_default=True).exists()

    # ------------------------------------------------------------------ profile

    @service_method(read_only=True, since="0.1.0")
    def profile(self, *, actor: Any, chart_id: UUID) -> ProfileInfo | None:
        """The nutrition profile of the chart's patient, or ``None`` before the first one is saved.

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound para prontuário ilegível, de outra organização ou sem espaço legível.
        Efeitos: nenhum.
        """
        policies.require_workspace(actor)
        row = policies.clinical_queryset(NutritionProfile, actor=actor, action="read", chart_id=chart_id).first()
        return _profile_info(row) if row is not None else None

    @service_method(read_only=False, since="0.1.0")
    def update_profile(
        self, *, actor: Any, chart_id: UUID, data: ProfileInput, expected_revision: int | None = None
    ) -> ProfileInfo:
        """Create (``expected_revision=None``) or change, with CAS, the nutrition profile of the chart's patient.

        Autorização: alteração no espaço **e** no prontuário.
        Erros: NotFound para prontuário ou espaço ilegíveis; Forbidden("chart_read_only") se só lê o
        prontuário; Forbidden se só lê o espaço; InvalidInput para padrão, restrição ou texto inválidos;
        Conflict("stale_revision") com a revisão desatualizada ou quando o perfil já existe e
        ``expected_revision`` é ``None``.
        Efeitos: grava o perfil e a data do último registro do Nutri no prontuário.
        """
        from django.utils import timezone

        values = _clean_profile(data)
        # Both sides first, so a refusal of either answers like it (NotFound), never as a stale revision.
        policies.require_workspace(actor)
        policies.clinical_chart(actor=actor, chart_id=chart_id)
        existing = policies.clinical_queryset(NutritionProfile, actor=actor, action="read", chart_id=chart_id).first()
        if existing is None:
            if expected_revision is not None:
                raise Conflict("stale_revision")
            container, chart = policies.require_clinical_create(NutritionProfile, actor=actor, chart_id=chart_id)
            row = NutritionProfile(
                organization_id=container.organization_id,
                workspace=container,
                chart_id=chart.sysid,
                archive_id=chart.archive_id,
                patient_id=chart.patient_id,
                last_entry_at=timezone.now(),
                **values,
            )
            row.save()
            return _profile_info(row)
        if expected_revision is None:
            raise Conflict("stale_revision")
        row = policies.clinical_row(
            NutritionProfile, actor=actor, row_id=existing.pk, field="chart_id", write=True, lock=True
        )
        common.check_revision(row, expected_revision)
        if any(getattr(row, name) != value for name, value in values.items()):
            common.apply_changes(row, {**values, "last_entry_at": timezone.now()})
        return _profile_info(row)

    # ------------------------------------------------------------------ what the nutritionist may use

    @service_method(read_only=True, since="0.1.0")
    def my_scope(self, *, actor: Any) -> CouncilScope:
        """What the actor may prescribe and order: everything for an active CRM, the selection for an active CRN, nothing else.

        Autorização: qualquer membro com a app ativa; a seleção só conta para quem lê o espaço.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        return council_scope(actor=actor)

    @service_method(read_only=True, since="0.1.0")
    def can_configure_scope(self, *, actor: Any) -> bool:
        """Whether the actor may change the selection: ``apps.manage`` **and** an active CRN record **and** a writable workspace.

        Autorização: qualquer membro com a app ativa.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        from skeleton.service_api.access import AccessService

        if "apps.manage" not in AccessService().capabilities(actor=actor):
            return False
        scope = council_scope(actor=actor)
        if not (scope.active and scope.council == "crn"):
            return False
        try:
            policies.workspace(actor, write=True)
        except (NotFound, Forbidden):
            return False
        return True

    @service_method(read_only=True, since="0.1.0")
    def scope_items(self, *, actor: Any) -> tuple[ScopeItemInfo, ...]:
        """The current version of the package's list, each item with whether the organization enabled it.

        Autorização: leitura do espaço.
        Erros: NotFound sem espaço legível.
        Efeitos: nenhum.
        """
        policies.require_workspace(actor)
        enabled = set(_selection_rows(actor).filter(enabled=True).values_list("kind", "item_code"))
        from .council import custom_items

        rows = ScopeCatalogItem.objects.filter(is_current=True).order_by("kind", "group", "label", "code")
        package = tuple(
            ScopeItemInfo(row.kind, row.code, row.label, row.group, row.reference, (row.kind, row.code) in enabled)
            for row in rows
        )
        return package + tuple(
            _custom_info(row, (row.kind, row.code) in enabled)
            for row in custom_items(actor=actor, include_inactive=True)
        )

    @service_method(read_only=True, since="0.1.0")
    def scope_version(self, *, actor: Any) -> ScopeVersion:
        """The selection as it stands, to compare (CAS) and to photograph in a prescription or an order.

        Autorização: leitura do espaço.
        Erros: NotFound sem espaço legível.
        Efeitos: nenhum.
        """
        policies.require_workspace(actor)
        return _scope_version(list(_selection_rows(actor)))

    @service_method(read_only=False, since="0.1.0")
    def set_scope(
        self, *, actor: Any, enabled: tuple[tuple[str, str], ...], expected_token: str, note: str = ""
    ) -> ScopeVersion:
        """Replace the selection: the ``(kind, code)`` pairs given are enabled, every other item of the list is not.

        Autorização: a capacidade ``apps.manage`` **e** ficha de profissional ativa com CRN **e**
        alteração no espaço (``can_configure_scope``).
        Erros: Forbidden para quem não pode configurar; NotFound sem espaço legível; InvalidInput
        para par fora da versão corrente da lista ou nota acima de 300 caracteres;
        Conflict("stale_revision") quando a seleção mudou desde ``expected_token``.
        Efeitos: grava só os itens que mudaram, com quem decidiu (pessoa e conselho) e quando; a
        auditoria do núcleo guarda o histórico. Documento já emitido não muda.
        """
        from django.utils import timezone

        if not self.can_configure_scope(actor=actor):
            raise Forbidden(
                gettext("Só um nutricionista com conselho ativo e acesso de administração altera esta lista.")
            )
        if not isinstance(note, str) or len(note) > 300:
            raise InvalidInput({"note": [gettext("Use até 300 caracteres.")]})
        if not isinstance(enabled, tuple) or not all(isinstance(pair, tuple) and len(pair) == 2 for pair in enabled):
            raise InvalidInput({"enabled": [gettext("Use pares (tipo, código).")]})
        from .council import custom_items

        catalog = set(ScopeCatalogItem.objects.filter(is_current=True).values_list("kind", "code"))
        catalog |= {(row.kind, row.code) for row in custom_items(actor=actor)}
        wanted = set(enabled)
        unknown = wanted - catalog
        if unknown:
            raise InvalidInput(
                {"enabled": [gettext("Item fora da lista: %(item)s.") % {"item": sorted(unknown)[0][1]}]}
            )
        container = policies.require_workspace_create(NutritionistScopeSelection, actor=actor)
        rows = {
            (row.kind, row.item_code): row
            for row in policies.workspace_queryset(
                NutritionistScopeSelection, actor=actor, action="update"
            ).select_for_update()
        }
        if _scope_version(list(rows.values())).token != expected_token:
            raise Conflict("stale_revision")
        scope = council_scope(actor=actor)
        now = timezone.now()
        decision = {
            "decided_by_id": actor.pk,
            "decided_by_council_label": scope.council_label[:40],
            "decided_at": now,
            "note": note.strip(),
        }
        for kind, code in sorted(catalog):
            want = (kind, code) in wanted
            row = rows.get((kind, code))
            if row is None:
                if want:
                    row = NutritionistScopeSelection(
                        organization_id=container.organization_id,
                        workspace=container,
                        kind=kind,
                        item_code=code,
                        enabled=True,
                        **decision,
                    )
                    row.save()
                    rows[(kind, code)] = row
            elif row.enabled != want:
                common.apply_changes(row, {"enabled": want, **decision})
        return _scope_version(list(rows.values()))

    @service_method(read_only=False, since="0.2.0")
    def add_scope_item(self, *, actor: Any, data: ScopeItemInput, idempotency_key: str) -> ScopeItemInfo:
        """Add an item of the organization to the list (#89): it comes not enabled, like the package's.

        Autorização: a mesma de ``set_scope`` (``can_configure_scope``).
        Erros: Forbidden para quem não pode configurar; NotFound sem espaço legível; InvalidInput por
        campo (``kind``, ``label``, ``group``, ``reference``, ``category``, ``unit``, ``daily_min``,
        ``daily_max``) ou quando já há item próprio com o mesmo nome e tipo.
        Efeitos: grava o item com o código ``org.<nome>`` e quem o cadastrou (conselho); a mesma chave
        devolve o já criado.
        """
        if not self.can_configure_scope(actor=actor):
            raise Forbidden(
                gettext("Só um nutricionista com conselho ativo e acesso de administração altera esta lista.")
            )
        values = _clean_custom_item(data, actor=actor)
        key = common.key(idempotency_key)
        container = policies.require_workspace_create(ScopeCustomItem, actor=actor)
        sysid = common.deterministic_id("scope-item", actor, key)
        rows = policies.workspace_queryset(ScopeCustomItem, actor=actor, action="read")
        row = rows.filter(pk=sysid).first()
        if row is None:
            code = f"org.{_slug(values['label'])}"
            if rows.filter(code=code).exists():
                raise InvalidInput({"label": [gettext("Já há um item próprio com este nome.")]})
            row = ScopeCustomItem(
                sysid=sysid,
                organization_id=container.organization_id,
                workspace=container,
                code=code,
                author_id=actor.pk,
                author_council_label=council_scope(actor=actor).council_label[:40],
                **values,
            )
            row.save()
        enabled = _selection_rows(actor).filter(kind=row.kind, item_code=row.code, enabled=True).exists()
        return _custom_info(row, enabled)

    @service_method(read_only=False, since="0.2.0")
    def set_scope_item_active(
        self, *, actor: Any, item_id: UUID, active: bool, expected_revision: int
    ) -> ScopeItemInfo:
        """Deactivate (or reactivate) an item of the organization; deactivating also takes it out of the selection.

        Autorização: a mesma de ``set_scope``.
        Erros: Forbidden para quem não pode configurar; NotFound para item ilegível; InvalidInput para
        ``active`` que não é sim ou não; Conflict("stale_revision").
        Efeitos: marca ``is_active`` (nada é apagado); documento já emitido não muda.
        """
        from django.utils import timezone

        if not self.can_configure_scope(actor=actor):
            raise Forbidden(
                gettext("Só um nutricionista com conselho ativo e acesso de administração altera esta lista.")
            )
        if type(active) is not bool:
            raise InvalidInput({"active": [gettext("Informe sim ou não.")]})
        row = (
            policies.workspace_queryset(ScopeCustomItem, actor=actor, action="update")
            .filter(pk=as_uuid(item_id, field="item_id"))
            .select_for_update()
            .first()
        )
        if row is None:
            raise NotFound()
        common.check_revision(row, expected_revision)
        common.apply_changes(row, {"is_active": active})
        if not active:
            scope = council_scope(actor=actor)
            for selection in policies.workspace_queryset(
                NutritionistScopeSelection, actor=actor, action="update"
            ).filter(kind=row.kind, item_code=row.code, enabled=True):
                common.apply_changes(
                    selection,
                    {
                        "enabled": False,
                        "decided_by_id": actor.pk,
                        "decided_by_council_label": scope.council_label[:40],
                        "decided_at": timezone.now(),
                        "note": gettext("Item próprio desativado."),
                    },
                )
        return _custom_info(
            row,
            False
            if not active
            else _selection_rows(actor).filter(kind=row.kind, item_code=row.code, enabled=True).exists(),
        )

    # ------------------------------------------------------------------ validation by the organization

    @service_method(read_only=True, since="0.2.0")
    def can_validate(self, *, actor: Any) -> bool:
        """Whether the actor validates formulas and reference data: ``apps.manage`` **and** an active CRN or CRM
        record **and** a writable workspace.

        Autorização: qualquer membro com a app ativa.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        from skeleton.service_api.access import AccessService

        if "apps.manage" not in AccessService().capabilities(actor=actor):
            return False
        scope = council_scope(actor=actor)
        if not (scope.active and scope.council in ("crn", "crm")):
            return False
        try:
            policies.workspace(actor, write=True)
        except (NotFound, Forbidden):
            return False
        return True

    @service_method(read_only=True, since="0.2.0")
    def validation_status(self, *, actor: Any) -> ValidationStatus:
        """The live validations of the organization whose fingerprint matches the current content.

        A validation of another fingerprint (a file changed under the same version) does not count.
        Answered once per request (``request_memo``). Without a readable workspace, nothing is validated.
        Autorização: leitura do espaço (sem ela, o mapa vem vazio).
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """

        def load() -> ValidationStatus:
            from . import validation

            try:
                policies.require_workspace(actor)
            except NotFound:
                return ValidationStatus(())
            current = {item.key: item.fingerprint for item in validation.formula_items() + validation.refdata_items()}
            rows = policies.workspace_queryset(ReferenceValidation, actor=actor, action="read").filter(
                revoked_at__isnull=True
            )
            found: dict[tuple[str, str, str], ValidationInfo] = {}
            for row in rows.order_by("validated_at"):
                key = (row.kind, row.code, row.version)
                if row.kind != ValidationKind.FOOD_SOURCE and current.get(key) != row.fingerprint:
                    continue
                found[key] = _validation_info(row)
            return ValidationStatus(tuple(sorted(found.items())))

        return request_memo("med_nutrition.validation_status", getattr(actor, "pk", None), load)

    @service_method(read_only=True, since="0.2.0")
    def validation_items(self, *, actor: Any) -> tuple[ValidationItemInfo, ...]:
        """Every formula version, reference file and loaded food table, each with its live validation.

        Autorização: leitura do espaço.
        Erros: NotFound sem espaço legível.
        Efeitos: nenhum.
        """
        from . import validation

        policies.require_workspace(actor)
        rows = {
            (row.kind, row.code, row.version, row.fingerprint): row
            for row in policies.workspace_queryset(ReferenceValidation, actor=actor, action="read").filter(
                revoked_at__isnull=True
            )
        }
        return tuple(
            ValidationItemInfo(
                item.kind,
                item.code,
                item.version,
                item.fingerprint,
                item.label,
                item.group,
                item.citation,
                _validation_info(row) if (row := rows.get((*item.key, item.fingerprint))) else None,
            )
            for item in validation.catalog(actor=actor)
        )

    @service_method(read_only=False, since="0.2.0")
    def validate(
        self, *, actor: Any, kind: str, code: str, version: str, fingerprint: str, note: str = ""
    ) -> ValidationInfo:
        """Record that the actor validated this exact version (by its fingerprint) for the organization.

        Autorização: ``can_validate`` (``apps.manage``, ficha ativa com CRN ou CRM, alteração no espaço).
        Erros: Forbidden para quem não pode validar; NotFound sem espaço legível; InvalidInput para
        item fora do catálogo ou com outra impressão digital (o conteúdo mudou) e nota acima de 300
        caracteres; Conflict("already_validated") quando já há validação viva do item.
        Efeitos: grava quem (nome e conselho da ficha) e quando; a auditoria do núcleo guarda o registro.
        """
        from django.utils import timezone

        from applications.med_scheduling.service_api import SchedulingService

        from . import validation

        if not self.can_validate(actor=actor):
            raise Forbidden(gettext("Só um profissional com conselho ativo e acesso de administração valida."))
        if not isinstance(note, str) or len(note) > 300:
            raise InvalidInput({"note": [gettext("Use até 300 caracteres.")]})
        items = {(item.kind, item.code, item.version): item for item in validation.catalog(actor=actor)}
        item = items.get((kind, code, version))
        if item is None or item.fingerprint != fingerprint:
            raise InvalidInput({"item": [gettext("O item mudou ou não está mais na lista. Confira e valide de novo.")]})
        container = policies.require_workspace_create(ReferenceValidation, actor=actor)
        live = policies.workspace_queryset(ReferenceValidation, actor=actor, action="read").filter(
            kind=kind, code=code, version=version, fingerprint=fingerprint, revoked_at__isnull=True
        )
        if live.exists():
            raise Conflict("already_validated")
        professional = SchedulingService().my_professional(actor=actor)
        row = ReferenceValidation(
            organization_id=container.organization_id,
            workspace=container,
            kind=kind,
            code=code,
            version=version,
            fingerprint=fingerprint,
            validated_by_id=actor.pk,
            validated_by_name=(professional.display_name if professional else "")[:160],
            validated_by_council_label=(professional.council_label if professional else "")[:40],
            validated_at=timezone.now(),
            note=note.strip(),
        )
        row.save()
        return _validation_info(row)

    @service_method(read_only=False, since="0.2.0")
    def revoke_validation(self, *, actor: Any, validation_id: UUID, expected_revision: int) -> None:
        """Revoke a live validation: the row keeps who validated and gains when and by whom it was revoked.

        Autorização: ``can_validate``.
        Erros: Forbidden para quem não pode validar; NotFound para validação ilegível ou já revogada;
        Conflict("stale_revision") quando a linha mudou desde ``expected_revision``.
        Efeitos: marca ``revoked_at`` (nada é apagado); o item volta a "Não validado pela clínica".
        """
        from django.utils import timezone

        if not self.can_validate(actor=actor):
            raise Forbidden(gettext("Só um profissional com conselho ativo e acesso de administração valida."))
        row = (
            policies.workspace_queryset(ReferenceValidation, actor=actor, action="update")
            .filter(pk=as_uuid(validation_id), revoked_at__isnull=True)
            .select_for_update()
            .first()
        )
        if row is None:
            raise NotFound()
        common.check_revision(row, expected_revision)
        common.apply_changes(row, {"revoked_at": timezone.now(), "revoked_by_id": actor.pk})

    # ------------------------------------------------------------------ chart templates

    @service_method(read_only=False, since="0.1.0")
    def create_templates(self, *, actor: Any, archive_id: UUID | None = None, idempotency_key: str) -> tuple[UUID, ...]:
        """Create in the clinical archive the encounter templates of the specialty (nutrology, nutrition).

        Each template brings the nutrition anamnesis and the assessment summary of this app, through
        ``RecordsService.create_template``; the archive is ``archive_id`` or the default one the actor writes.
        Autorização: leitura do espaço e a do prontuário (alteração no arquivo).
        Erros: NotFound sem espaço legível ou para arquivo ilegível; os do serviço do prontuário.
        Efeitos: grava os modelos no arquivo; a mesma chave do mesmo ator devolve os já criados.
        """
        from applications.med_records.service_api import RecordsService, TemplateSectionInput

        from .sections import ANAMNESIS, SUMMARY, TEMPLATES

        key = common.key(idempotency_key)
        policies.require_workspace(actor)
        created = []
        for position, (name, specialty) in enumerate(TEMPLATES):
            info = RecordsService().create_template(
                actor=actor,
                name=str(name),
                kind="encounter",
                archive_id=archive_id,
                specialty=str(specialty),
                sections=(TemplateSectionInput(ANAMNESIS), TemplateSectionInput(SUMMARY)),
                idempotency_key=f"med_nutrition:{key}:{position}",
            )
            created.append(info.sysid)
        return tuple(created)


# ============================================================================ assessments (#23)


@dataclass(frozen=True, slots=True)
class AssessmentHeader:
    """An assessment without its measures: what lists, the timeline and the slots show."""

    sysid: UUID
    code: str
    chart_id: UUID
    patient_id: UUID
    assessed_at: datetime
    status: str
    author_id: UUID
    weight_kg: Decimal | None
    bmi: Decimal | None
    bmi_class: str
    revision: int
    waist_cm: Decimal | None = None
    fat_percent: Decimal | None = None
    fat_protocol: str = ""
    target_kcal: int | None = None
    bmi_zscore: Decimal | None = None
    age_days: int = 0
    age_months: int = 0
    supersedes_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class CompositionInfo:
    protocol_code: str
    protocol_version: int
    fat_formula: str
    fat_formula_version: int
    body_density: Decimal | None
    fat_percent: Decimal
    fat_mass_kg: Decimal | None
    lean_mass_kg: Decimal | None
    checked: bool
    source: str = "calculated"
    device: str = ""
    measured_on: date | None = None


@dataclass(frozen=True, slots=True)
class BioimpedanceRefusal:
    """A refused line of the file: its number, the column and the reason code; never a value."""

    line: int
    column: str
    reason: str


@dataclass(frozen=True, slots=True)
class BioimpedanceImport:
    """``AssessmentService.import_bioimpedance``: the assessment, the line used (``None`` when no line is dated
    in the 7 days up to the assessment: nothing was written), the valid lines and the refused ones."""

    info: AssessmentInfo
    used_line: int | None
    valid_lines: int
    refused: tuple[BioimpedanceRefusal, ...]


@dataclass(frozen=True, slots=True)
class GrowthInfo:
    indicator: str
    reference: str
    value: Decimal
    zscore: Decimal
    percentile: Decimal
    classification: str


@dataclass(frozen=True, slots=True)
class GrowthPoint:
    """A point of a WHO curve: one indicator of an assessment, with the person's age on that day."""

    assessment_id: UUID
    assessed_at: datetime
    age_days: int
    age_months: int
    value: Decimal
    zscore: Decimal
    percentile: Decimal


@dataclass(frozen=True, slots=True)
class EnergyInfo:
    """RN-02 and RN-03: the BMR formula with its version and the four parts, never only the total."""

    bmr_formula: str
    bmr_formula_version: int
    bmr_kcal: int
    activity_factor: Decimal
    activities: tuple[tuple[str, str, Decimal, int, int], ...]
    activities_kcal: int
    clinical_adjustments: tuple[tuple[str, int, str], ...]
    adjustments_kcal: int
    tee_kcal: int
    target_kcal: int | None
    target_macros: tuple[tuple[str, int], ...]
    checked: bool
    sysid: UUID | None = None
    outdated: bool = False
    """A measure changed after the energy was computed: compute again before finalizing."""


@dataclass(frozen=True, slots=True)
class AssessmentInfo:
    header: AssessmentHeader
    encounter_id: UUID | None
    supersedes_id: UUID | None
    sex: str
    age_days: int
    age_months: int
    bmi_zscore: Decimal | None
    note: str
    measures: tuple[tuple[str, Decimal], ...]
    compositions: tuple[CompositionInfo, ...]
    growth: tuple[GrowthInfo, ...]
    sealed: bool
    seal_digest: str
    writable: bool
    energy: EnergyInfo | None = None
    pregnancy_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class ProtocolOption:
    code: str
    label: str
    available: bool
    reason: str
    checked: bool
    missing_skinfolds: int = 0


@dataclass(frozen=True, slots=True)
class PreviousMeasure:
    """The last value of a measure before an assessment, and when it was taken (not always in the last one)."""

    code: str
    value: Decimal
    assessed_at: datetime


@dataclass(frozen=True, slots=True)
class PreviousAssessment:
    """``AssessmentService.previous``: the finalized assessment before one, to show side by side.

    ``measures`` has the last value of each measure ever taken before it, with its date;
    ``compositions`` are of ``header`` only. ``target_kcal`` and ``target_at`` are of the last energy target.
    """

    header: AssessmentHeader
    measures: tuple[PreviousMeasure, ...]
    compositions: tuple[CompositionInfo, ...]
    target_kcal: int | None = None
    target_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class AssessmentPreview:
    """``AssessmentService.preview``: what the measures being typed give, computed by the code that saves them."""

    bmi: Decimal | None
    bmi_class: str
    bmi_zscore: Decimal | None
    compositions: tuple[CompositionInfo, ...]
    protocols: tuple[ProtocolOption, ...]
    refused: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class FinalizeResult:
    """The sealed assessment and what happened to the summary in the encounter of the chart."""

    assessment: AssessmentInfo
    summary_saved: bool
    summary_reason: str


def _headline_headers(rows: Any, actor: Any) -> tuple[AssessmentHeader, ...]:
    """The headers of the assessments of ``rows``, already authorized, with the headline values of each one
    (weight, waist, body fat, energy target).

    The values come in one read per table for all the assessments (#112): as subqueries of the first read,
    each of the five repeated the whole access rule in the statement."""
    from .models import AnthropometricMeasure, BodyCompositionResult, EnergyAssessment

    found = list(rows)
    if not found:
        return ()
    ids = [row.pk for row in found]

    def children(model: type, order: str) -> Any:
        rows = policies.child_queryset(model, actor=actor, action="read", field="assessment", parents=ids)
        return rows.order_by(order, "sysid")

    measures: dict[tuple[UUID, str], Decimal] = {}
    for pk, measure, value in (
        children(AnthropometricMeasure, "sysid")
        .filter(measure__in=("weight_kg", "waist_cm"))
        .values_list("assessment_id", "measure", "value")
    ):
        measures.setdefault((pk, measure), value)
    # The first protocol by code, the same one the chart's summary carries (``assessments.summary_data``).
    fats: dict[UUID, tuple[Decimal | None, str]] = {}
    for pk, percent, protocol in children(BodyCompositionResult, "protocol_code").values_list(
        "assessment_id", "fat_percent", "protocol_code"
    ):
        fats.setdefault(pk, (percent, protocol))
    targets: dict[UUID, int | None] = {}
    for pk, target in children(EnergyAssessment, "sysid").values_list("assessment_id", "target_kcal"):
        targets.setdefault(pk, target)
    return tuple(
        _assessment_header(
            row,
            measures.get((row.pk, "weight_kg")),
            waist=measures.get((row.pk, "waist_cm")),
            fat=fats.get(row.pk, (None, ""))[0],
            fat_protocol=fats.get(row.pk, (None, ""))[1],
            target=targets.get(row.pk),
        )
        for row in found
    )


CHART_ASSESSMENTS = 200  # The most assessments ``AssessmentService.assessments`` lists.


def _chart_assessments(actor: Any, chart_id: object) -> tuple[AssessmentHeader, ...]:
    """The assessments of a chart, newest first, read once per request (#112): the list of the patient's tab and
    the weighings of the pregnancy are the same rows. ``NotFound`` for an unreadable chart."""
    from .models import Assessment

    pk = as_uuid(chart_id, field="chart_id")

    def load() -> tuple[AssessmentHeader, ...]:
        rows = policies.clinical_queryset(Assessment, actor=actor, action="read", chart_id=pk)
        return _headline_headers(rows.order_by("-assessed_at", "sysid")[:CHART_ASSESSMENTS], actor)

    return request_memo("med_nutrition.chart_assessments", pk, load)


def _assessment_header(
    row: Any,
    weight: Decimal | None,
    *,
    waist: Decimal | None = None,
    fat: Decimal | None = None,
    fat_protocol: str = "",
    target: int | None = None,
) -> AssessmentHeader:
    return AssessmentHeader(
        row.pk,
        row.code,
        row.chart_id,
        row.patient_id,
        row.assessed_at,
        row.status,
        row.author_id,
        weight,
        row.bmi,
        row.bmi_class,
        row.revision,
        waist,
        fat,
        fat_protocol,
        target,
        row.bmi_zscore,
        row.age_days,
        row.age_months,
        row.supersedes_id,
    )


def _composition_infos(rows: Any) -> tuple[CompositionInfo, ...]:
    return tuple(
        CompositionInfo(
            item.protocol_code,
            item.protocol_version,
            item.fat_formula,
            item.fat_formula_version,
            item.body_density,
            item.fat_percent,
            item.fat_mass_kg,
            item.lean_mass_kg,
            item.checked,
            item.source,
            str(item.inputs.get("aparelho", "")) if item.source == "bioimpedance" else "",
            _iso_date(item.inputs.get("data")) if item.source == "bioimpedance" else None,
        )
        for item in rows.order_by("protocol_code")
    )


def _children(model: type, actor: Any, row: Any) -> Any:
    return policies.child_queryset(model, actor=actor, action="read", field="assessment", parents=[row.pk])


def _assessment_info(actor: Any, row: Any) -> AssessmentInfo:
    from .models import AnthropometricMeasure, BodyCompositionResult, GrowthAssessment

    measure_rows = list(_children(AnthropometricMeasure, actor, row))
    measures = {item.measure: item.value for item in measure_rows}
    compositions = _composition_infos(_children(BodyCompositionResult, actor, row))
    growth_rows = tuple(
        GrowthInfo(item.indicator, item.reference, item.value, item.zscore, item.percentile, item.classification)
        for item in _children(GrowthAssessment, actor, row).order_by("indicator")
    )
    from .models import EnergyAssessment

    energy_row = _children(EnergyAssessment, actor, row).first()
    energy = None
    if energy_row is not None:
        energy = EnergyInfo(
            energy_row.bmr_formula,
            energy_row.bmr_formula_version,
            energy_row.bmr_kcal,
            energy_row.activity_factor,
            tuple((item[0], item[1], Decimal(item[2]), int(item[3]), int(item[4])) for item in energy_row.activities),
            energy_row.activities_kcal,
            tuple((item[0], int(item[1]), item[2]) for item in energy_row.clinical_adjustments),
            energy_row.adjustments_kcal,
            energy_row.tee_kcal,
            energy_row.target_kcal,
            tuple(sorted((key, int(value)) for key, value in energy_row.target_macros.items())),
            energy_row.checked,
            energy_row.pk,
            any(item.updated_at > energy_row.created_at for item in measure_rows),
        )
    return AssessmentInfo(
        _assessment_header(
            row,
            measures.get("weight_kg"),
            waist=measures.get("waist_cm"),
            fat=compositions[0].fat_percent if compositions else None,
            fat_protocol=compositions[0].protocol_code if compositions else "",
            target=energy.target_kcal if energy is not None else None,
        ),
        row.encounter_id,
        row.supersedes_id,
        row.sex,
        row.age_days,
        row.age_months,
        row.bmi_zscore,
        row.note,
        tuple(sorted(measures.items())),
        compositions,
        growth_rows,
        row.sealed_at is not None,
        row.seal_digest,
        row.sealed_at is None and row.author_id == actor.pk,
        energy,
        row.pregnancy_id,
    )


def _record_assessment_read(actor: Any, row: Any, via: str) -> None:
    from applications.med_records.service_api import RecordsService

    RecordsService().record_read(
        actor=actor,
        chart_id=row.chart_id,
        target_app=APP_LABEL,
        target_table="med_nutrition.assessment",
        target_id=row.pk,
        via=via,
    )


def _iso_date(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _protocol_options(row: Any, measures: dict[str, Decimal]) -> tuple[ProtocolOption, ...]:
    from .assessments import formula_values
    from .calc.registry import available

    values = formula_values(row, measures)
    options = [*available("density", values), *available("fat_percent", values)]
    return tuple(
        ProtocolOption(
            item.spec.code,
            str(item.spec.label),
            item.available,
            item.reason or "",
            item.spec.checked,
            sum(1 for name in item.spec.inputs if name.startswith("skinfold_") and name not in measures),
        )
        for item in sorted(options, key=lambda item: item.spec.code)
    )


def _own_draft(actor: Any, assessment_id: object, expected_revision: object) -> Any:
    """The actor's own draft, locked, with CAS: ``Conflict("final")`` once finalized, ``Forbidden`` for another author."""
    from .models import Assessment

    row = policies.clinical_row(
        Assessment, actor=actor, row_id=assessment_id, field="assessment_id", write=True, lock=True
    )
    if row.sealed_at is not None:
        raise Conflict("final", gettext("A avaliação já foi finalizada: corrija com uma nova avaliação."))
    if row.author_id != actor.pk:
        raise Forbidden(gettext("Só quem iniciou a avaliação a altera."))
    common.check_revision(row, expected_revision)
    return row


def _previewed_draft(actor: Any, assessment_id: object) -> Any:
    """The actor's own draft, only read: a preview is for who may save it, and takes no lock nor revision."""
    from .models import Assessment

    row = policies.clinical_row(Assessment, actor=actor, row_id=assessment_id, field="assessment_id", write=True)
    if row.sealed_at is not None:
        raise Conflict("final", gettext("A avaliação já foi finalizada: corrija com uma nova avaliação."))
    if row.author_id != actor.pk:
        raise Forbidden(gettext("Só quem iniciou a avaliação a altera."))
    return row


def _touch_profile(actor: Any, chart_id: UUID, when: Any) -> None:
    """The last entry of the Nutri in the chart (retention guard, RN-13), kept on the nutrition profile."""
    profile = policies.clinical_queryset(NutritionProfile, actor=actor, action="update", chart_id=chart_id).first()
    if profile is not None and profile.last_entry_at < when:
        common.apply_changes(profile, {"last_entry_at": when})


def _bioimpedance_file_message(error: Any) -> str:
    messages = {
        "empty": gettext("O arquivo está vazio."),
        "too_large": gettext("O arquivo passa de 256 KB."),
        "encoding": gettext("Salve o arquivo em UTF-8."),
        "header": gettext("A primeira linha deve ter os nomes das colunas, sem repetição."),
        "too_many_lines": gettext("O arquivo passa de 500 medições."),
    }
    if error.code == "missing_column":
        return gettext("Falta a coluna %(column)s.") % {"column": error.column}
    if error.code == "unknown_column":
        return gettext("Coluna desconhecida: %(column)s.") % {"column": error.column}
    return messages.get(error.code, gettext("Arquivo inválido."))


def _measure_message(reason: str) -> str:
    if reason == "unknown":
        return gettext("Medida desconhecida.")
    if reason == "not_a_number":
        return gettext("Use um número.")
    return gettext("Fora da faixa válida.")


def _active_pregnancy_id(actor: Any, chart_id: UUID) -> UUID | None:
    from .models import PregnancyFollowUp

    row = (
        policies.clinical_queryset(PregnancyFollowUp, actor=actor, action="read", chart_id=chart_id)
        .filter(status=PregnancyFollowUp.Status.ACTIVE)
        .first()
    )
    return row.pk if row is not None else None


def _create_assessment(
    actor: Any, *, chart_id: UUID, encounter_id: UUID | None, idempotency_key: str, supersedes: Any = None
) -> AssessmentInfo:
    from django.utils import timezone

    from applications.med_patients.service_api import PatientService
    from applications.med_records.service_api import RecordsService
    from skeleton.service_api.sequences import SequenceService

    from .assessments import age_of
    from .models import Assessment
    from .registration import ASSESSMENT_SEQUENCE

    key = common.key(idempotency_key)
    container, chart = policies.require_clinical_create(Assessment, actor=actor, chart_id=chart_id)
    sysid = common.deterministic_id("assessment", actor, key)
    existing = Assessment.objects.filter(pk=sysid).first()
    if existing is not None:
        return _assessment_info(actor, existing)
    encounter = None
    if encounter_id is not None:
        encounter = RecordsService().encounter(actor=actor, encounter_id=encounter_id).header
        if encounter.chart_id != chart.sysid:
            raise NotFound()
    patient = PatientService().get(actor=actor, patient_id=chart.patient_id)
    now = timezone.now()
    days, months = age_of(patient.birth_date, common.day_of(actor, now)) if patient.birth_date else (0, 0)
    row = Assessment(
        sysid=sysid,
        organization_id=container.organization_id,
        workspace=container,
        chart_id=chart.sysid,
        archive_id=chart.archive_id,
        patient_id=chart.patient_id,
        code=SequenceService().next_number(actor=actor, key=ASSESSMENT_SEQUENCE).formatted,
        assessed_at=now,
        author_id=actor.pk,
        encounter_id=encounter.sysid if encounter else None,
        supersedes_id=supersedes.pk if supersedes is not None else None,
        pregnancy_id=_active_pregnancy_id(actor, chart.sysid),
        sex=patient.sex if patient.sex in ("male", "female") else "unknown",
        age_days=days,
        age_months=months,
    )
    row.save()
    _touch_profile(actor, chart.sysid, now)
    if supersedes is not None:
        from .assessments import measures_of
        from .models import AnthropometricMeasure

        for code, value in measures_of(supersedes).items():
            AnthropometricMeasure(organization_id=row.organization_id, assessment=row, measure=code, value=value).save()
    return _assessment_info(actor, row)


class AssessmentService(ServiceAPI):
    """Nutrition assessments: measures, BMI, body composition and WHO growth, sealed when finalized (RF-09 to RF-11)."""

    app_label = APP_LABEL

    @service_method(read_only=False, since="0.1.0")
    def start(
        self, *, actor: Any, chart_id: UUID, encounter_id: UUID | None = None, idempotency_key: str
    ) -> AssessmentInfo:
        """Start a draft assessment of the chart's patient, optionally linked to an encounter of the chart.

        The sex and the age are read from the patient (``PatientService.get``) and photographed.
        Autorização: alteração no espaço **e** no prontuário; com ``encounter_id``, leitura do atendimento.
        Erros: NotFound para prontuário, espaço ou atendimento ilegíveis (ou de outro prontuário);
        Forbidden("chart_read_only"); Forbidden se só lê o espaço; InvalidInput para chave inválida.
        Efeitos: grava o rascunho com o código da sequência; a mesma chave do mesmo ator devolve o já criado.
        """
        return _create_assessment(
            actor=actor, chart_id=chart_id, encounter_id=encounter_id, idempotency_key=idempotency_key
        )

    @service_method(read_only=True, since="0.1.0")
    def assessment(self, *, actor: Any, assessment_id: UUID) -> AssessmentInfo:
        """One assessment with its measures and results; the read goes to the chart's trail.

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound.
        Efeitos: grava a leitura na trilha do prontuário (janela de 5 minutos do Core).
        """
        from .models import Assessment

        row = policies.clinical_row(Assessment, actor=actor, row_id=assessment_id, field="assessment_id")
        _record_assessment_read(actor, row, "page_med_nutrition_assessment")
        return _assessment_info(actor, row)

    @service_method(read_only=True, since="0.1.0")
    def assessments(self, *, actor: Any, chart_id: UUID) -> tuple[AssessmentHeader, ...]:
        """The assessments of the chart, newest first (the last 200), with only the headline values.

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: nenhum.
        """
        policies.require_workspace(actor)
        return _chart_assessments(actor, chart_id)

    @service_method(read_only=True, since="0.4.0")
    def of_encounter(self, *, actor: Any, chart_id: UUID, encounter_id: UUID) -> AssessmentHeader | None:
        """The newest assessment started from an attendance of the chart, draft or finalized; ``None`` without one.

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: nenhum.
        """
        from .models import Assessment

        policies.require_workspace(actor)
        rows = policies.clinical_queryset(Assessment, actor=actor, action="read", chart_id=chart_id).filter(
            encounter_id=as_uuid(encounter_id, field="encounter_id")
        )
        return next(iter(_headline_headers(rows.order_by("-created_at", "sysid")[:1], actor)), None)

    @service_method(read_only=True, since="0.4.0")
    def previous(self, *, actor: Any, assessment_id: UUID) -> PreviousAssessment | None:
        """The finalized assessment before this one in the chart, to compare with; ``None`` when it is the first.

        An assessment that a finalized one corrected, or that this one corrects, is left out. Each measure
        comes with its last value before this assessment, even when an older assessment has it.
        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound.
        Efeitos: grava a leitura da avaliação anterior na trilha do prontuário.
        """
        from .models import AnthropometricMeasure, Assessment, BodyCompositionResult

        row = policies.clinical_row(Assessment, actor=actor, row_id=assessment_id, field="assessment_id")
        chart = policies.clinical_queryset(Assessment, actor=actor, action="read", chart_id=row.chart_id)
        corrected = set(
            chart.filter(status=Assessment.Status.FINAL, supersedes_id__isnull=False).values_list(
                "supersedes_id", flat=True
            )
        )
        if row.supersedes_id is not None:
            corrected.add(row.supersedes_id)
        earlier = [
            item
            for item in chart.filter(status=Assessment.Status.FINAL, assessed_at__lt=row.assessed_at)
            .exclude(pk=row.pk)
            .order_by("-assessed_at", "sysid")[:200]
            if item.pk not in corrected
        ]
        if not earlier:
            return None
        order = {item.pk: index for index, item in enumerate(earlier)}
        found: dict[str, tuple[int, Decimal]] = {}
        for measure in policies.child_queryset(
            AnthropometricMeasure, actor=actor, action="read", field="assessment", parents=list(order)
        ):
            index = order[measure.assessment_id]
            if measure.measure not in found or index < found[measure.measure][0]:
                found[measure.measure] = (index, measure.value)
        last = earlier[0]
        _record_assessment_read(actor, last, "page_med_nutrition_assessment")
        headers = _headline_headers(earlier, actor)
        with_target = next((item for item in headers if item.target_kcal is not None), None)
        return PreviousAssessment(
            headers[0],
            tuple(
                PreviousMeasure(code, value, earlier[index].assessed_at)
                for code, (index, value) in sorted(found.items())
            ),
            _composition_infos(_children(BodyCompositionResult, actor, last)),
            with_target.target_kcal if with_target is not None else None,
            with_target.assessed_at if with_target is not None else None,
        )

    @service_method(read_only=True, since="0.4.0")
    def growth(self, *, actor: Any, assessment_id: UUID, indicator: str) -> tuple[GrowthPoint, ...]:
        """The points of a WHO indicator in the finalized assessments of the chart and in this one, oldest first.

        An assessment that a finalized one corrected is left out, unless it is this one.
        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound.
        Efeitos: nenhum; quem mostra a curva já registrou a leitura da avaliação na trilha.
        """
        from django.db.models import Q

        from .models import Assessment, GrowthAssessment

        row = policies.clinical_row(Assessment, actor=actor, row_id=assessment_id, field="assessment_id")
        found = list(
            policies.clinical_queryset(Assessment, actor=actor, action="read", chart_id=row.chart_id)
            .filter(Q(status=Assessment.Status.FINAL) | Q(pk=row.pk))
            .order_by("-assessed_at", "sysid")[:200]
        )
        corrected = {item.supersedes_id for item in found if item.status == Assessment.Status.FINAL} - {None, row.pk}
        shown = {item.pk: item for item in found if item.pk not in corrected}
        points = [
            GrowthPoint(
                item.assessment_id,
                shown[item.assessment_id].assessed_at,
                shown[item.assessment_id].age_days,
                shown[item.assessment_id].age_months,
                item.value,
                item.zscore,
                item.percentile,
            )
            for item in policies.child_queryset(
                GrowthAssessment, actor=actor, action="read", field="assessment", parents=list(shown)
            ).filter(indicator=indicator)
        ]
        return tuple(sorted(points, key=lambda point: point.assessed_at))

    @service_method(read_only=True, since="0.1.0")
    def protocols(self, *, actor: Any, assessment_id: UUID) -> tuple[ProtocolOption, ...]:
        """The body composition protocols with whether they apply to the assessment's measures, and why not.

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound.
        Efeitos: nenhum.
        """
        from .assessments import measures_of
        from .models import Assessment

        row = policies.clinical_row(Assessment, actor=actor, row_id=assessment_id, field="assessment_id")
        return _protocol_options(row, measures_of(row))

    @service_method(read_only=True, since="0.4.0")
    def preview(
        self,
        *,
        actor: Any,
        assessment_id: UUID,
        measures: tuple[tuple[str, Decimal], ...],
        protocols: tuple[str, ...] = (),
    ) -> AssessmentPreview:
        """What the measures being typed give, without writing: the BMI and its class, the composition of the
        chosen protocols and which protocols already have every skinfold.

        The code is the one ``set_measures`` and ``compute`` run, so the number shown is the number saved. A
        value that is not a number or is out of range is left out here: only saving refuses it.
        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput para pares malformados; Conflict("final").
        Efeitos: nenhum.
        """
        from .assessments import evaluate
        from .calc.anthropometry import MeasureError, check_measure

        if not isinstance(measures, tuple) or not all(isinstance(item, tuple) and len(item) == 2 for item in measures):
            raise InvalidInput({"measures": [gettext("Use pares (medida, valor).")]})
        if not isinstance(protocols, tuple) or len(protocols) > 10:
            raise InvalidInput({"protocols": [gettext("Escolha até 10 protocolos.")]})
        row = _previewed_draft(actor, assessment_id)
        clean: dict[str, Decimal] = {}
        for code, value in measures:
            try:
                clean[code] = check_measure(code, value)
            except MeasureError:
                continue
        results = evaluate(row, clean, tuple(dict.fromkeys(protocols)))
        return AssessmentPreview(
            results.bmi,
            results.bmi_class,
            results.bmi_zscore,
            tuple(
                CompositionInfo(
                    item.protocol_code,
                    item.protocol_version,
                    item.fat_formula,
                    item.fat_formula_version,
                    item.body_density,
                    item.fat_percent,
                    item.fat_mass_kg,
                    item.lean_mass_kg,
                    item.checked,
                )
                for item in sorted(results.compositions, key=lambda item: item.protocol_code)
            ),
            _protocol_options(row, clean),
            results.refused,
        )

    @service_method(read_only=False, since="0.1.0")
    def set_measures(
        self, *, actor: Any, assessment_id: UUID, measures: tuple[tuple[str, Decimal], ...], expected_revision: int
    ) -> AssessmentInfo:
        """Replace the measures of the actor's draft; the computed results are cleared (compute again).

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput em ``measures.<código>`` para medida desconhecida, que não
        é número ou fora da faixa válida; Conflict("final") ou Conflict("stale_revision").
        Efeitos: grava as medidas (exclusão lógica das retiradas) e limpa os resultados.
        """
        from .assessments import compute as recompute
        from .calc.anthropometry import MeasureError, check_measure
        from .models import AnthropometricMeasure

        if not isinstance(measures, tuple) or not all(isinstance(item, tuple) and len(item) == 2 for item in measures):
            raise InvalidInput({"measures": [gettext("Use pares (medida, valor).")]})
        clean: dict[str, Decimal] = {}
        errors: dict[str, list[str]] = {}
        for code, value in measures:
            if value in (None, ""):
                continue
            try:
                clean[code] = check_measure(code, value)
            except MeasureError as error:
                errors[f"measures.{code}"] = [_measure_message(error.reason)]
        if errors:
            raise InvalidInput(errors)
        row = _own_draft(actor, assessment_id, expected_revision)
        current = {item.measure: item for item in AnthropometricMeasure.objects.filter(assessment=row)}
        for code, item in current.items():
            if code not in clean:
                item.delete()
            elif item.value != clean[code]:
                common.apply_changes(item, {"value": clean[code]})
        for code, value in clean.items():
            if code not in current:
                AnthropometricMeasure(
                    organization_id=row.organization_id, assessment=row, measure=code, value=value
                ).save()
        recompute(row, ())
        row.save(update_fields={"bmi", "bmi_class", "bmi_zscore", "bmi_formula_version"})
        return _assessment_info(actor, row)

    @service_method(read_only=False, since="0.2.0")
    def import_bioimpedance(
        self, *, actor: Any, assessment_id: UUID, content: bytes, expected_revision: int
    ) -> BioimpedanceImport:
        """Import the canonical CSV of bioimpedance into the actor's draft (RF-12, ADR-006).

        The latest line dated from 7 days before the assessment to its date becomes the composition result
        of source ``bioimpedance`` (protocol ``bia``), replacing an earlier import; the measures of the
        assessment are not changed. The file is read in memory and never kept.
        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput em ``file`` para o arquivo recusado inteiro (vazio, grande
        demais, sem cabeçalho, coluna obrigatória ausente ou desconhecida); Conflict("final") ou
        Conflict("stale_revision").
        Efeitos: grava o resultado (exclusão lógica do anterior); devolve as linhas recusadas, por número e
        coluna, sem valor.
        """

        from .calc.bioimpedance import BioimpedanceFileError, pick, read
        from .models import BodyCompositionResult

        row = _own_draft(actor, assessment_id, expected_revision)
        if not isinstance(content, bytes):
            raise InvalidInput({"file": [gettext("Envie o arquivo CSV.")]})
        try:
            parsed = read(content, today=common.today(actor))
        except BioimpedanceFileError as error:
            raise InvalidInput({"file": [_bioimpedance_file_message(error)]}) from None
        refused = tuple(BioimpedanceRefusal(item.line, item.column, item.reason) for item in parsed.refused)
        chosen = pick(parsed.measurements, assessed_on=common.day_of(actor, row.assessed_at))
        if chosen is None:
            return BioimpedanceImport(_assessment_info(actor, row), None, len(parsed.measurements), refused)
        for item in BodyCompositionResult.objects.filter(
            assessment=row, source=BodyCompositionResult.Source.BIOIMPEDANCE
        ):
            item.delete()
        inputs = {
            "data": chosen.measured_on.isoformat(),
            "linha": chosen.line,
            "aparelho": chosen.device,
            "derivados": list(chosen.derived),
        }
        for name, value in (
            ("peso_kg", chosen.weight_kg),
            ("agua_pct", chosen.water_percent),
            ("gordura_visceral", chosen.visceral_fat),
        ):
            if value is not None:
                inputs[name] = str(value)
        BodyCompositionResult(
            organization_id=row.organization_id,
            assessment=row,
            protocol_code="bia",
            protocol_version=1,
            inputs=inputs,
            fat_percent=chosen.fat_percent,
            fat_mass_kg=chosen.fat_mass_kg,
            lean_mass_kg=chosen.lean_mass_kg,
            checked=False,
            source=BodyCompositionResult.Source.BIOIMPEDANCE,
        ).save()
        row.save(update_fields={"bmi", "bmi_class", "bmi_zscore", "bmi_formula_version"})
        return BioimpedanceImport(_assessment_info(actor, row), chosen.line, len(parsed.measurements), refused)

    @service_method(read_only=False, since="0.1.0")
    def compute(
        self, *, actor: Any, assessment_id: UUID, protocols: tuple[str, ...] = (), expected_revision: int
    ) -> AssessmentInfo:
        """Compute BMI and its class, the WHO indicators for the age and the chosen composition protocols.

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput em ``protocols.<código>`` com o motivo de cada protocolo
        que não se aplica; Conflict("final") ou Conflict("stale_revision").
        Efeitos: substitui os resultados do rascunho, cada um com o código e a versão da fórmula (RN-06).
        """
        from .assessments import compute as recompute

        if not isinstance(protocols, tuple) or len(protocols) > 10:
            raise InvalidInput({"protocols": [gettext("Escolha até 10 protocolos.")]})
        row = _own_draft(actor, assessment_id, expected_revision)
        refused = recompute(row, tuple(dict.fromkeys(protocols)))
        if refused:
            raise InvalidInput({f"protocols.{code}": [reason] for code, reason in refused})
        row.save(update_fields={"bmi", "bmi_class", "bmi_zscore", "bmi_formula_version"})
        return _assessment_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def finalize(self, *, actor: Any, assessment_id: UUID, expected_revision: int) -> FinalizeResult:
        """Finalize and seal the actor's draft; write the summary in the linked draft encounter of the same author.

        The refusal of the records app (encounter signed or of another author) does not undo the
        finalization: the result says what happened.
        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; Conflict("empty") sem peso nem estatura; Conflict("final") ou
        Conflict("stale_revision").
        Efeitos: sela a avaliação (medidas e resultados no selo), publica
        ``med_nutrition.assessment_finalized`` (código, prontuário, paciente, situação) e atualiza o
        último registro do Nutri no prontuário.
        """
        from django.db import transaction
        from django.utils import timezone

        from applications.med_records.service_api import RecordsService
        from skeleton.records.sealing import seal_record
        from skeleton.service_api import ServiceError
        from skeleton.service_api.events import EventService

        from .assessments import measures_of, seal_payload, summary_data
        from .models import Assessment
        from .sections import SUMMARY

        row = _own_draft(actor, assessment_id, expected_revision)
        if not {"weight_kg", "height_cm"} & set(measures_of(row)):
            raise Conflict("empty", gettext("Registre ao menos o peso ou a estatura antes de finalizar."))
        common.apply_changes(row, {"status": Assessment.Status.FINAL})
        current = Assessment.objects.get(pk=row.pk)
        sealed = seal_record(current, user=actor, expected_revision=current.revision, extra=seal_payload(current))
        EventService().publish(
            actor=actor,
            event_type="med_nutrition.assessment_finalized",
            record_id=sealed.pk,
            data=(
                ("code", sealed.code),
                ("chart", str(sealed.chart_id)),
                ("patient", str(sealed.patient_id)),
                ("status", sealed.status),
            ),
        )
        _touch_profile(actor, sealed.chart_id, timezone.now())
        saved, reason = False, ""
        if sealed.encounter_id is not None:
            records = RecordsService()
            try:
                encounter = records.encounter(actor=actor, encounter_id=sealed.encounter_id).header
                if encounter.signed or encounter.author_id != actor.pk:
                    reason = gettext("O atendimento já foi assinado ou é de outro profissional.")
                else:
                    with transaction.atomic():
                        records.save_section(
                            actor=actor,
                            encounter_id=encounter.sysid,
                            section_type=SUMMARY,
                            data=summary_data(sealed),
                            expected_revision=encounter.revision,
                        )
                    saved = True
            except ServiceError as error:
                reason = str(error)
        return FinalizeResult(_assessment_info(actor, sealed), saved, reason)

    @service_method(read_only=False, since="0.1.0")
    def supersede(self, *, actor: Any, assessment_id: UUID, idempotency_key: str) -> AssessmentInfo:
        """Start a new draft that corrects a finalized assessment, with its measures copied (RN-12).

        Autorização: leitura da avaliação e alteração no espaço **e** no prontuário.
        Erros: NotFound; Forbidden; Conflict("draft") para avaliação ainda em rascunho.
        Efeitos: grava o rascunho novo com ``supersedes``; a mesma chave devolve o já criado.
        """
        from .models import Assessment

        old = policies.clinical_row(Assessment, actor=actor, row_id=assessment_id, field="assessment_id")
        if old.sealed_at is None:
            raise Conflict("draft", gettext("Corrija o próprio rascunho; só uma avaliação finalizada é substituída."))
        return _create_assessment(
            actor=actor, chart_id=old.chart_id, encounter_id=None, idempotency_key=idempotency_key, supersedes=old
        )


# ============================================================================ energy and pregnancy (#26, #27)


@dataclass(frozen=True, slots=True)
class EnergyOption:
    code: str
    label: str
    available: bool
    reason: str
    checked: bool
    kcal: int | None = None


@dataclass(frozen=True, slots=True)
class EnergyPreview:
    """``AssessmentService.energy_preview``: the parts of the expenditure being filled in, computed by the code
    that saves them."""

    bmr_formula: str
    bmr_formula_version: int
    bmr_kcal: int
    activity_factor: Decimal
    with_activity_kcal: int
    activities_kcal: int
    clinical_adjustments: tuple[tuple[str, int, str], ...]
    adjustments_kcal: int
    tee_kcal: int
    target_kcal: int | None
    checked: bool


def _energy_values(row: Any, pa_level: str = "") -> dict[str, Any]:
    from .assessments import formula_values, measures_of
    from .models import BodyCompositionResult

    values = formula_values(row, measures_of(row))
    lean = (
        BodyCompositionResult.objects.filter(assessment=row, lean_mass_kg__isnull=False)
        .order_by("protocol_code")
        .values_list("lean_mass_kg", flat=True)
        .first()
    )
    if lean is not None:
        values["lean_mass_kg"] = str(lean)
    if pa_level:
        values["pa_level"] = pa_level
    return values


def _pregnancy_adjustment(actor: Any, row: Any) -> tuple[str, int, str] | None:
    """The energy added by the trimester of the assessment's pregnancy, as an identified clinical adjustment."""

    from .calc.pregnancy import ENERGY, gestational_age
    from .models import PregnancyFollowUp

    if row.pregnancy_id is None:
        return None
    pregnancy = PregnancyFollowUp.objects.filter(pk=row.pregnancy_id).first()
    if pregnancy is None:
        return None
    age = gestational_age(
        on=common.day_of(actor, row.assessed_at),
        lmp=pregnancy.lmp_date,
        ultrasound_date=pregnancy.ultrasound_date,
        ultrasound_weeks=pregnancy.ultrasound_weeks,
    )
    kcal = int(ENERGY.evaluate({"trimester": age.trimester}))
    if not kcal:
        return None
    label = {"t2": gettext("Gestação, 2º trimestre (IOM)"), "t3": gettext("Gestação, 3º trimestre (IOM)")}[
        age.trimester
    ]
    return (f"pregnancy_{age.trimester}", kcal, label)


def _energy_options(row: Any, pa_level: str) -> tuple[EnergyOption, ...]:
    from .calc.registry import FormulaError, available

    values = _energy_values(row, pa_level)

    def kcal(item: Any) -> int | None:
        if not item.available:
            return None
        try:
            return int(item.spec.evaluate(values).quantize(Decimal(1)))
        except FormulaError:
            return None

    return tuple(
        EnergyOption(
            item.spec.code, str(item.spec.label), item.available, item.reason or "", item.spec.checked, kcal(item)
        )
        for item in available("bmr", values)
    )


def _clean_energy(
    *,
    bmr_formula: str,
    activity_factor: object,
    activities: object,
    clinical_adjustments: object,
    target_kcal: object,
    target_macros: tuple[tuple[str, int], ...],
    pa_level: str,
) -> dict[str, Any]:
    """The parameters of the expenditure, validated once for ``set_energy`` and ``energy_preview``."""
    try:
        factor = Decimal(str(activity_factor))
    except Exception:  # noqa: BLE001 - any parse failure is the same refusal
        raise InvalidInput({"activity_factor": [gettext("Use um número.")]}) from None
    if not Decimal(1) <= factor <= Decimal("2.5"):
        raise InvalidInput({"activity_factor": [gettext("Use um fator de 1,0 a 2,5.")]})
    if target_kcal is not None and (type(target_kcal) is not int or not 300 <= target_kcal <= 10000):
        raise InvalidInput({"target_kcal": [gettext("Use de 300 a 10.000 kcal.")]})
    macros = dict(target_macros)
    if set(macros) - {"protein_g", "carbohydrate_g", "lipid_g"} or any(
        type(value) is not int or not 0 <= value <= 2000 for value in macros.values()
    ):
        raise InvalidInput({"target_macros": [gettext("Use proteína, carboidrato e lipídio em gramas.")]})
    if not isinstance(activities, tuple) or not isinstance(clinical_adjustments, tuple) or len(activities) > 20:
        raise InvalidInput({"activities": [gettext("Informe até 20 atividades.")]})
    return {
        "bmr_formula": bmr_formula,
        "activity_factor": factor,
        "activities": activities,
        "clinical_adjustments": clinical_adjustments,
        "target_kcal": target_kcal,
        "target_macros": macros,
        "pa_level": pa_level,
    }


def _energy_parts(actor: Any, row: Any, values: dict[str, Any]) -> tuple[Any, Decimal, list, list, Any]:
    """The formula, the factor used, the activities, the adjustments and the four parts of the expenditure."""
    from .calc.energy import INCLUDES_ACTIVITY, breakdown, mets_catalog
    from .calc.registry import FormulaError, get

    try:
        spec = get(values["bmr_formula"])
    except KeyError:
        raise InvalidInput({"bmr_formula": [gettext("Fórmula desconhecida.")]}) from None
    formula_values = _energy_values(row, values["pa_level"])
    try:
        bmr = spec.evaluate(formula_values)
    except FormulaError as error:
        raise InvalidInput({"bmr_formula": [str(error)]}) from None
    factor = Decimal(1) if spec.code in INCLUDES_ACTIVITY else values["activity_factor"]
    catalog = {item.code: item for item in mets_catalog()}
    activities = []
    for code, minutes, days in values["activities"]:
        if code not in catalog:
            raise InvalidInput({"activities": [gettext("Atividade desconhecida.")]})
        if not (0 < int(minutes) <= 600 and 0 < int(days) <= 7):
            raise InvalidInput({"activities": [gettext("Use de 1 a 600 minutos e de 1 a 7 dias por semana.")]})
        activities.append((code, str(catalog[code].label), str(catalog[code].met), int(minutes), int(days)))
    adjustments = [(code, int(kcal), str(reason)[:120]) for code, kcal, reason in values["clinical_adjustments"]]
    automatic = _pregnancy_adjustment(actor, row)
    if automatic is not None and all(code != automatic[0] for code, _kcal, _reason in adjustments):
        adjustments.append(automatic)
    weight = formula_values.get("weight_kg")
    try:
        parts = breakdown(
            bmr=bmr,
            activity_factor=factor,
            weight_kg=Decimal(weight) if weight else None,
            activities=[(Decimal(met), Decimal(minutes), Decimal(days)) for _c, _l, met, minutes, days in activities],
            adjustments=[Decimal(kcal) for _code, kcal, _reason in adjustments],
        )
    except FormulaError as error:
        raise InvalidInput({"activities": [str(error)]}) from None
    return spec, factor, activities, adjustments, parts


def _set_energy(actor: Any, row: Any, values: dict[str, Any]) -> None:
    from .models import EnergyAssessment

    spec, factor, activities, adjustments, parts = _energy_parts(actor, row, values)
    for old in EnergyAssessment.objects.filter(assessment=row):
        old.delete()
    EnergyAssessment(
        organization_id=row.organization_id,
        assessment=row,
        bmr_formula=spec.code,
        bmr_formula_version=spec.version,
        bmr_kcal=int(parts.bmr_kcal),
        activity_factor=factor,
        activities=activities,
        activities_kcal=int(parts.activities_kcal),
        clinical_adjustments=adjustments,
        adjustments_kcal=int(parts.adjustments_kcal),
        tee_kcal=int(parts.tee_kcal),
        target_kcal=values["target_kcal"],
        target_macros=dict(values["target_macros"]),
        checked=spec.checked,
    ).save()


def _energy_methods():
    """The energy methods of ``AssessmentService``, defined here and attached below to keep the class readable."""

    @service_method(read_only=True, since="0.1.0")
    def energy_formulas(self, *, actor: Any, assessment_id: UUID, pa_level: str = "") -> tuple[EnergyOption, ...]:
        """The BMR formulas with whether they apply to the assessment (Cunningham and Katch-McArdle need the lean mass).

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound.
        Efeitos: nenhum.
        """
        from .models import Assessment

        row = policies.clinical_row(Assessment, actor=actor, row_id=assessment_id, field="assessment_id")
        return _energy_options(row, pa_level)

    @service_method(read_only=False, since="0.1.0")
    def set_energy(
        self,
        *,
        actor: Any,
        assessment_id: UUID,
        bmr_formula: str,
        activity_factor: Decimal,
        activities: tuple[tuple[str, int, int], ...] = (),
        clinical_adjustments: tuple[tuple[str, int, str], ...] = (),
        target_kcal: int | None = None,
        target_macros: tuple[tuple[str, int], ...] = (),
        pa_level: str = "",
        expected_revision: int,
    ) -> AssessmentInfo:
        """The energy expenditure of the actor's draft (RN-02, RN-03): the chosen formula (no hidden default), the
        activity factor, the activities in METs (code, minutes, days per week) and the clinical adjustments; with an
        active pregnancy, its trimester's addition comes as an identified adjustment.

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput em ``bmr_formula`` (desconhecida ou inaplicável, com o motivo),
        ``activity_factor``, ``activities``, ``target_kcal`` ou ``target_macros``; Conflict("final") ou
        Conflict("stale_revision").
        Efeitos: substitui o gasto energético do rascunho, com a fórmula e a versão.
        """
        values = _clean_energy(
            bmr_formula=bmr_formula,
            activity_factor=activity_factor,
            activities=activities,
            clinical_adjustments=clinical_adjustments,
            target_kcal=target_kcal,
            target_macros=target_macros,
            pa_level=pa_level,
        )
        row = _own_draft(actor, assessment_id, expected_revision)
        _set_energy(actor, row, values)
        row.save(update_fields={"note"})
        return _assessment_info(actor, row)

    @service_method(read_only=True, since="0.4.0")
    def energy_preview(
        self,
        *,
        actor: Any,
        assessment_id: UUID,
        bmr_formula: str,
        activity_factor: Decimal,
        activities: tuple[tuple[str, int, int], ...] = (),
        clinical_adjustments: tuple[tuple[str, int, str], ...] = (),
        target_kcal: int | None = None,
        pa_level: str = "",
    ) -> EnergyPreview:
        """The parts of the expenditure being filled in, without writing: the validation and the calculation are the
        ones of ``set_energy``, so the total shown is the total saved.

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput nos campos de ``set_energy``; Conflict("final").
        Efeitos: nenhum.
        """
        values = _clean_energy(
            bmr_formula=bmr_formula,
            activity_factor=activity_factor,
            activities=activities,
            clinical_adjustments=clinical_adjustments,
            target_kcal=target_kcal,
            target_macros=(),
            pa_level=pa_level,
        )
        row = _previewed_draft(actor, assessment_id)
        spec, factor, _activities, adjustments, parts = _energy_parts(actor, row, values)
        return EnergyPreview(
            spec.code,
            spec.version,
            int(parts.bmr_kcal),
            factor,
            int(parts.bmr_with_activity_kcal),
            int(parts.activities_kcal),
            tuple(adjustments),
            int(parts.adjustments_kcal),
            int(parts.tee_kcal),
            target_kcal,
            spec.checked,
        )

    return energy_formulas, set_energy, energy_preview


AssessmentService.energy_formulas, AssessmentService.set_energy, AssessmentService.energy_preview = _energy_methods()


@dataclass(frozen=True, slots=True)
class PregnancyInput:
    pre_pregnancy_weight_kg: Decimal
    height_cm: Decimal
    lmp_date: date | None = None
    ultrasound_date: date | None = None
    ultrasound_weeks: Decimal | None = None
    twins: bool = False


@dataclass(frozen=True, slots=True)
class PregnancyInfo:
    sysid: UUID
    chart_id: UUID
    patient_id: UUID
    lmp_date: date | None
    ultrasound_date: date | None
    ultrasound_weeks: Decimal | None
    pre_pregnancy_weight_kg: Decimal
    height_cm: Decimal
    pre_pregnancy_bmi: Decimal
    twins: bool
    status: str
    ended_on: date | None
    gestational_days: int | None
    trimester: str
    gain_class: str
    gain_low_kg: Decimal | None
    gain_high_kg: Decimal | None
    revision: int


@dataclass(frozen=True, slots=True)
class PregnancyWeighing:
    """An assessment with weight during the pregnancy, against the IOM range of the gestational age of its day.

    ``situation`` is ``below``, ``within`` or ``above`` the expected range, or empty without a range.
    """

    assessment_id: UUID
    status: str
    weighed_on: date
    gestational_days: int
    weight_kg: Decimal
    gain_kg: Decimal
    expected_low_kg: Decimal | None
    expected_high_kg: Decimal | None
    situation: str


def _pregnancy_info(actor: Any, row: Any) -> PregnancyInfo:

    from .calc.pregnancy import gain_target, gestational_age
    from .calc.registry import FormulaError

    days, trimester = None, ""
    if row.status == "active":
        try:
            age = gestational_age(
                on=common.today(actor),
                lmp=row.lmp_date,
                ultrasound_date=row.ultrasound_date,
                ultrasound_weeks=row.ultrasound_weeks,
            )
            days, trimester = age.days, age.trimester
        except FormulaError:
            pass
    target = gain_target(row.pre_pregnancy_bmi, twins=row.twins)
    return PregnancyInfo(
        row.pk,
        row.chart_id,
        row.patient_id,
        row.lmp_date,
        row.ultrasound_date,
        row.ultrasound_weeks,
        row.pre_pregnancy_weight_kg,
        row.height_cm,
        row.pre_pregnancy_bmi,
        row.twins,
        row.status,
        row.ended_on,
        days,
        trimester,
        target.bmi_class if target else "",
        target.total_low if target else None,
        target.total_high if target else None,
        row.revision,
    )


def _clean_pregnancy(actor: Any, data: object) -> dict[str, Any]:

    from .calc.anthropometry import MeasureError, check_measure
    from .calc.pregnancy import gestational_age
    from .calc.registry import FormulaError

    if not isinstance(data, PregnancyInput):
        raise InvalidInput({"data": [gettext("Use PregnancyInput.")]})
    try:
        weight = check_measure("weight_kg", data.pre_pregnancy_weight_kg)
        height = check_measure("height_cm", data.height_cm)
    except MeasureError as error:
        raise InvalidInput({error.code: [gettext("Fora da faixa válida.")]}) from None
    try:
        gestational_age(
            on=common.today(actor),
            lmp=data.lmp_date,
            ultrasound_date=data.ultrasound_date,
            ultrasound_weeks=data.ultrasound_weeks,
        )
    except FormulaError as error:
        raise InvalidInput({"lmp_date": [str(error)]}) from None
    meters = height / Decimal(100)
    return {
        "lmp_date": data.lmp_date,
        "ultrasound_date": data.ultrasound_date if data.ultrasound_weeks is not None else None,
        "ultrasound_weeks": data.ultrasound_weeks if data.ultrasound_date is not None else None,
        "pre_pregnancy_weight_kg": weight.quantize(Decimal("0.1")),
        "height_cm": height.quantize(Decimal("0.1")),
        "pre_pregnancy_bmi": (weight / (meters * meters)).quantize(Decimal("0.1")),
        "twins": bool(data.twins),
    }


class PregnancyService(ServiceAPI):
    """The follow-up of a pregnancy in a chart: dating, the IOM gain range and the trimester (RF-33, RN-04)."""

    app_label = APP_LABEL

    @service_method(read_only=False, since="0.1.0")
    def start(self, *, actor: Any, chart_id: UUID, data: PregnancyInput, idempotency_key: str) -> PregnancyInfo:
        """Start the follow-up of a pregnancy; the pre-pregnancy BMI is computed from the weight and height (RN-04).

        Autorização: alteração no espaço **e** no prontuário.
        Erros: NotFound; Forbidden; InvalidInput para peso, estatura ou datas inválidas;
        Conflict("integrity_conflict") com outra gestação ativa no prontuário.
        Efeitos: grava o acompanhamento; a mesma chave do mesmo ator devolve o já criado.
        """
        from django.db import IntegrityError, transaction
        from django.utils import timezone

        from .models import PregnancyFollowUp

        values = _clean_pregnancy(actor, data)
        key = common.key(idempotency_key)
        container, chart = policies.require_clinical_create(PregnancyFollowUp, actor=actor, chart_id=chart_id)
        sysid = common.deterministic_id("pregnancy", actor, key)
        existing = PregnancyFollowUp.objects.filter(pk=sysid).first()
        if existing is not None:
            return _pregnancy_info(actor, existing)
        row = PregnancyFollowUp(
            sysid=sysid,
            organization_id=container.organization_id,
            workspace=container,
            chart_id=chart.sysid,
            archive_id=chart.archive_id,
            patient_id=chart.patient_id,
            started_by_id=actor.pk,
            **values,
        )
        try:
            with transaction.atomic():
                row.save()
        except IntegrityError:
            raise Conflict("integrity_conflict", gettext("Já há uma gestação ativa neste prontuário.")) from None
        _touch_profile(actor, chart.sysid, timezone.now())
        return _pregnancy_info(actor, row)

    @service_method(read_only=True, since="0.1.0")
    def active(self, *, actor: Any, chart_id: UUID) -> PregnancyInfo | None:
        """The active pregnancy of the chart, or ``None``.

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: nenhum.
        """
        from .models import PregnancyFollowUp

        policies.require_workspace(actor)
        row = (
            policies.clinical_queryset(PregnancyFollowUp, actor=actor, action="read", chart_id=chart_id)
            .filter(status=PregnancyFollowUp.Status.ACTIVE)
            .first()
        )
        if row is None:
            return None
        info = _pregnancy_info(actor, row)
        return request_memo("med_nutrition.pregnancy", info.sysid, lambda: info)

    @service_method(read_only=True, since="0.4.0")
    def weighings(self, *, actor: Any, pregnancy_id: UUID) -> tuple[PregnancyWeighing, ...]:
        """The assessments with weight during the pregnancy (drafts too), oldest first, each with the gain since
        the weight before the pregnancy and the range the IOM expects at that gestational age.

        An assessment that a finalized one corrected is left out. Empty while the dating is unknown.
        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound.
        Efeitos: nenhum; quem mostra as pesagens registra a leitura na trilha do prontuário.
        """
        from .calc.pregnancy import expected_gain, gain_target, gestational_age
        from .calc.registry import FormulaError
        from .models import PregnancyFollowUp

        pk = as_uuid(pregnancy_id, field="pregnancy_id")
        # The pregnancy that ``active`` read and the assessments of the tab, when the page has them already (#112).
        row = request_memo(
            "med_nutrition.pregnancy",
            pk,
            lambda: _pregnancy_info(
                actor, policies.clinical_row(PregnancyFollowUp, actor=actor, row_id=pk, field="pregnancy_id")
            ),
        )
        headers = _chart_assessments(actor, row.chart_id)
        corrected = {item.supersedes_id for item in headers if item.status == "final" and item.supersedes_id}
        target = gain_target(row.pre_pregnancy_bmi, twins=row.twins)
        found = []
        for header in reversed(headers):
            day = common.day_of(actor, header.assessed_at)
            if header.weight_kg is None or header.sysid in corrected or (row.ended_on and day > row.ended_on):
                continue
            try:
                age = gestational_age(
                    on=day,
                    lmp=row.lmp_date,
                    ultrasound_date=row.ultrasound_date,
                    ultrasound_weeks=row.ultrasound_weeks,
                )
            except FormulaError:
                # Before the pregnancy, or after its possible end: not a weighing of it.
                continue
            gain = header.weight_kg - row.pre_pregnancy_weight_kg
            low, high = expected_gain(target, age.days // 7) if target else (None, None)
            situation = ""
            if low is not None and high is not None:
                situation = "below" if gain < low else "above" if gain > high else "within"
            found.append(
                PregnancyWeighing(
                    header.sysid, header.status, day, age.days, header.weight_kg, gain, low, high, situation
                )
            )
        return tuple(found)

    @service_method(read_only=False, since="0.1.0")
    def update(self, *, actor: Any, pregnancy_id: UUID, data: PregnancyInput, expected_revision: int) -> PregnancyInfo:
        """Correct the dating, the weight before pregnancy, the height or twins, with CAS.

        Autorização: alteração no espaço **e** no prontuário.
        Erros: NotFound; Forbidden; InvalidInput; Conflict("ended") ou Conflict("stale_revision").
        Efeitos: grava o que mudou.
        """
        from .models import PregnancyFollowUp

        values = _clean_pregnancy(actor, data)
        row = policies.clinical_row(
            PregnancyFollowUp, actor=actor, row_id=pregnancy_id, field="pregnancy_id", write=True, lock=True
        )
        if row.status != PregnancyFollowUp.Status.ACTIVE:
            raise Conflict("ended")
        common.check_revision(row, expected_revision)
        common.apply_changes(row, values)
        return _pregnancy_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def end(self, *, actor: Any, pregnancy_id: UUID, ended_on: date, expected_revision: int) -> PregnancyInfo:
        """End the follow-up (birth or another ending), with CAS.

        Autorização: alteração no espaço **e** no prontuário.
        Erros: NotFound; Forbidden; InvalidInput para data futura; Conflict("ended") ou Conflict("stale_revision").
        Efeitos: grava a situação encerrada e a data.
        """

        from .models import PregnancyFollowUp

        if not isinstance(ended_on, date) or ended_on > common.today(actor):
            raise InvalidInput({"ended_on": [gettext("Informe uma data até hoje.")]})
        row = policies.clinical_row(
            PregnancyFollowUp, actor=actor, row_id=pregnancy_id, field="pregnancy_id", write=True, lock=True
        )
        if row.status != PregnancyFollowUp.Status.ACTIVE:
            raise Conflict("ended")
        common.check_revision(row, expected_revision)
        common.apply_changes(row, {"status": PregnancyFollowUp.Status.ENDED, "ended_on": ended_on})
        return _pregnancy_info(actor, row)


# ============================================================================ the patient's status (#69)

STATUS_ASSESSMENTS = 5


@dataclass(frozen=True, slots=True)
class PatientNutritionStatus:
    """``NutritionService.patient_status``: what the header highlight and the summary panel show."""

    assessments: tuple[AssessmentHeader, ...]
    pregnancy: PregnancyInfo | None
    plan: PlanHeader | None


@dataclass(frozen=True, slots=True)
class DraftWork:
    """A draft of the actor: ``kind`` is ``plan`` or ``assessment``."""

    kind: str
    sysid: UUID
    code: str
    chart_id: UUID
    patient_id: UUID
    created_at: datetime


@dataclass(frozen=True, slots=True)
class PendingWork:
    """``NutritionService.pending_work``: what the actor started, and the plans of theirs about to end."""

    drafts: tuple[DraftWork, ...]
    ending_plans: tuple[PlanHeader, ...]


PENDING_LIMIT = 5  # Of each kind: a box of the home, not a list.
PLAN_ENDING_DAYS = 7
CHART_PLANS = 200  # The most plans ``PlanService.plans`` lists.


def _patient_status(actor: Any, patient_id: UUID) -> PatientNutritionStatus:
    """The read behind ``NutritionService.patient_status``: authorized here, kept for the request there."""
    from django.db.models import Q

    from .models import Assessment, MealPlan, PregnancyFollowUp

    policies.require_workspace(actor)
    charts = policies.patient_charts(actor=actor, patient_id=patient_id)
    if not charts:
        return PatientNutritionStatus((), None, None)
    order = {chart.sysid: index for index, chart in enumerate(charts)}
    finals = policies.charts_queryset(Assessment, actor=actor, charts=charts).filter(status="final")
    # At most one active pregnancy per chart (a unique constraint): the first chart's, with a known age.
    pregnancies = [
        _pregnancy_info(actor, row)
        for row in policies.charts_queryset(PregnancyFollowUp, actor=actor, charts=charts).filter(
            status=PregnancyFollowUp.Status.ACTIVE
        )
    ]
    pregnancy = min(pregnancies, key=lambda item: (item.gestational_days is None, order[item.chart_id]), default=None)
    # The plan in force: in the first chart that has one, its newest finalized plan whose validity has not ended.
    today = common.today(actor)
    newest: dict[UUID, Any] = {}
    for row in (
        policies.charts_queryset(MealPlan, actor=actor, charts=charts)
        .filter(Q(ends_on__isnull=True) | Q(ends_on__gte=today), status="final")
        .order_by("-created_at", "sysid")[:200]
    ):
        newest.setdefault(row.chart_id, row)
    plan = min(newest.values(), key=lambda row: order[row.chart_id], default=None)
    return PatientNutritionStatus(
        _headline_headers(finals.order_by("-assessed_at", "sysid")[:STATUS_ASSESSMENTS], actor),
        pregnancy,
        _plan_header(plan) if plan is not None else None,
    )


def keep_patient_status(
    *,
    actor: Any,
    patient_id: UUID,
    assessments: tuple[AssessmentHeader, ...],
    pregnancy: PregnancyInfo | None,
    plans: tuple[PlanHeader, ...],
) -> None:
    """Answer ``patient_status`` for the rest of the request with the lists the patient's tab already read (#112).

    Only for a patient with a single readable chart, whose complete lists these are: the same rows that
    ``_patient_status`` would read again for the header highlight. A full list may have left rows out, and
    then nothing is kept. ``request_memo`` keeps it for this actor and drops it at the first write.
    """
    if len(policies.patient_charts(actor=actor, patient_id=patient_id)) != 1:
        return
    if len(assessments) >= CHART_ASSESSMENTS or len(plans) >= CHART_PLANS:
        return
    today = common.today(actor)
    final = tuple(item for item in assessments if item.status == "final")[:STATUS_ASSESSMENTS]
    plan = next((item for item in plans if item.status == "final" and (item.ends_on or today) >= today), None)
    status = PatientNutritionStatus(final, pregnancy, plan)
    request_memo("med_nutrition.patient_status", as_uuid(patient_id, field="patient_id"), lambda: status)


def pregnancy_status(*, actor: Any, patient_id: UUID, on: date) -> str | None:
    """The trimester of the patient's active pregnancy on a date, for the lab results of the Core (``None`` otherwise)."""
    from applications.med_records.service_api import RecordsService

    from .calc.pregnancy import gestational_age
    from .calc.registry import FormulaError
    from .models import PregnancyFollowUp

    try:
        policies.require_workspace(actor)
    except NotFound:
        return None
    for chart in RecordsService().charts_for_patient(actor=actor, patient_id=patient_id):
        row = (
            policies.clinical_queryset(PregnancyFollowUp, actor=actor, action="read", chart_id=chart.sysid)
            .filter(status=PregnancyFollowUp.Status.ACTIVE)
            .first()
        )
        if row is None:
            continue
        try:
            return gestational_age(
                on=on, lmp=row.lmp_date, ultrasound_date=row.ultrasound_date, ultrasound_weeks=row.ultrasound_weeks
            ).trimester
        except FormulaError:
            return None
    return None


# ============================================================================ dietary surveys (#29, #30)

SURVEY_KINDS = ("recall_24h", "habitual_day", "ffq")
SURVEY_ITEM_LIMIT = 300


@dataclass(frozen=True, slots=True)
class SurveyItemInput:
    """One food of a survey. ``measure`` is ``""`` (``quantity`` in grams), ``"serving"`` (the label's serving) or the
    sysid of a household measure of the food; ``times`` per ``period`` (``day``, ``week``, ``month``) only in a
    food frequency questionnaire."""

    food_ref: str
    quantity: Decimal
    measure: str = ""
    meal: str = ""
    times: int = 1
    period: str = "day"


@dataclass(frozen=True, slots=True)
class SurveyItemInfo:
    sysid: UUID
    position: int
    meal: str
    food_ref: str
    food_name: str
    source_code: str
    source_version: str
    measure_key: str
    measure_label: str
    measure_grams: Decimal | None
    quantity: Decimal
    grams: Decimal
    times: int
    period: str
    daily_grams: Decimal
    energy_kcal: Decimal | None


@dataclass(frozen=True, slots=True)
class SurveyHeader:
    sysid: UUID
    code: str
    chart_id: UUID
    patient_id: UUID
    kind: str
    surveyed_at: datetime
    reference_date: date | None
    status: str
    author_id: UUID
    energy_kcal: Decimal | None
    revision: int


@dataclass(frozen=True, slots=True)
class SurveyInfo:
    header: SurveyHeader
    encounter_id: UUID | None
    sex: str
    age_months: int
    life_stage: str
    note: str
    items: tuple[SurveyItemInfo, ...]
    # Daily totals per nutrient, unrounded; ``incomplete`` names those some item lacked.
    totals: tuple[tuple[str, Decimal], ...]
    incomplete: tuple[str, ...]
    sealed: bool
    seal_digest: str
    writable: bool


@dataclass(frozen=True, slots=True)
class DriComparisonInfo:
    """One nutrient of the survey against the DRI of the photographed profile; ``intake`` rounded for output."""

    nutrient: str
    intake: Decimal | None
    ear: Decimal | None
    rda: Decimal | None
    ai: Decimal | None
    ul: Decimal | None
    cdrr: Decimal | None
    status: str
    percent: int | None
    source: str
    checked: bool


def _survey_header(row: Any) -> SurveyHeader:
    energy = row.totals.get("energy_kcal")
    return SurveyHeader(
        row.pk,
        row.code,
        row.chart_id,
        row.patient_id,
        row.kind,
        row.surveyed_at,
        row.reference_date,
        row.status,
        row.author_id,
        Decimal(energy) if energy is not None else None,
        row.revision,
    )


def _survey_item_info(item: Any) -> SurveyItemInfo:
    from .surveys import item_daily_grams, nutrients_of

    daily = item_daily_grams(item)
    energy = nutrients_of(item).get("energy_kcal")
    return SurveyItemInfo(
        item.pk,
        item.position,
        item.meal,
        item.food_ref,
        item.food_name,
        item.source_code,
        item.source_version,
        item.measure_key,
        item.measure_label,
        item.measure_grams,
        item.quantity,
        item.grams,
        item.times,
        item.period,
        daily,
        energy * daily / 100 if energy is not None else None,
    )


def _survey_info(actor: Any, row: Any) -> SurveyInfo:
    from .models import DietarySurveyItem

    items = policies.child_queryset(DietarySurveyItem, actor=actor, action="read", field="survey", parents=[row.pk])
    return SurveyInfo(
        _survey_header(row),
        row.encounter_id,
        row.sex,
        row.age_months,
        row.life_stage,
        row.note,
        tuple(_survey_item_info(item) for item in items.order_by("position", "sysid")),
        tuple((code, Decimal(value)) for code, value in row.totals.items()),
        tuple(row.incomplete),
        row.sealed_at is not None,
        row.seal_digest,
        row.sealed_at is None and row.author_id == actor.pk,
    )


def _check_survey_details(actor: Any, *, kind: object, reference_date: object, lactating: object) -> None:
    if kind not in SURVEY_KINDS:
        raise InvalidInput({"kind": [gettext("Escolha o tipo de inquérito.")]})
    if reference_date is not None and (
        not isinstance(reference_date, date)
        or isinstance(reference_date, datetime)
        or reference_date > common.today(actor)
    ):
        raise InvalidInput({"reference_date": [gettext("Use uma data que já passou.")]})
    if type(lactating) is not bool:
        raise InvalidInput({"lactating": [gettext("Informe sim ou não.")]})


def _life_stage(*, sex: str, pregnant: bool, lactating: bool) -> str:
    """The life stage photographed for the DRI: pregnancy, lactation or none."""
    if not lactating:
        return "pregnancy" if pregnant else ""
    if sex != "female" or pregnant:
        raise InvalidInput({"lactating": [gettext("Só para paciente do sexo feminino, sem gestação ativa.")]})
    return "lactation"


def _own_survey(actor: Any, survey_id: object, expected_revision: object) -> Any:
    """The actor's own draft survey, locked, with CAS: ``Conflict("final")`` once finalized."""
    from .models import DietarySurvey

    row = policies.clinical_row(DietarySurvey, actor=actor, row_id=survey_id, field="survey_id", write=True, lock=True)
    if row.sealed_at is not None:
        raise Conflict("final", gettext("O inquérito já foi finalizado."))
    if row.author_id != actor.pk:
        raise Forbidden(gettext("Só quem iniciou o inquérito o altera."))
    common.check_revision(row, expected_revision)
    return row


def _clean_item(data: object, kind: str) -> SurveyItemInput:
    from .calc.intake import MAX_TIMES, PERIOD_DAYS

    if not isinstance(data, SurveyItemInput):
        raise InvalidInput({"data": [gettext("Informe o item do inquérito.")]})
    errors: dict[str, list[str]] = {}
    try:
        quantity = Decimal(str(data.quantity))
        if not quantity.is_finite() or not Decimal(0) < quantity <= Decimal(5000) or quantity.as_tuple().exponent < -3:
            raise ValueError
    except (ValueError, ArithmeticError):
        errors["quantity"] = [gettext("Use uma quantidade maior que zero.")]
        quantity = Decimal(0)
    if not isinstance(data.meal, str) or len(data.meal) > 60:
        errors["meal"] = [gettext("Use até 60 caracteres.")]
    if not isinstance(data.measure, str) or len(data.measure) > 40:
        errors["measure"] = [gettext("Medida inválida.")]
    if kind == "ffq":
        if data.period not in PERIOD_DAYS:
            errors["period"] = [gettext("Use por dia, por semana ou por mês.")]
        if type(data.times) is not int or not 1 <= data.times <= MAX_TIMES:
            errors["times"] = [gettext("Use de 1 a 50 vezes.")]
    elif data.times != 1 or data.period != "day":
        errors["times"] = [gettext("A frequência é só do questionário de frequência alimentar.")]
    if errors:
        raise InvalidInput(errors)
    return SurveyItemInput(data.food_ref, quantity, data.measure, data.meal.strip(), data.times, data.period)


def _food_vector(actor: Any, ref: object) -> Any:
    from applications.med_foods.service_api import FoodService

    if not isinstance(ref, str):
        raise InvalidInput({"food_ref": [gettext("Escolha um alimento.")]})
    try:
        (vector,) = FoodService().food_vectors(actor=actor, refs=(ref,))
    except (NotFound, InvalidInput):
        raise InvalidInput({"food_ref": [gettext("Alimento não encontrado na biblioteca.")]}) from None
    return vector


def _measure(vector: Any, key: str) -> Any:
    """The chosen measure of the food: ``None`` for grams; ``InvalidInput`` when the food has no such measure."""
    if key == "":
        return None
    for measure in vector.measures:
        if (key == "serving" and measure.sysid is None) or str(measure.sysid) == key:
            return measure
    raise InvalidInput({"measure": [gettext("Este alimento não tem essa medida.")]})


class SurveyService(ServiceAPI):
    """Dietary surveys (RF-07, RF-08): items photographed from the food library, daily totals and the DRI."""

    app_label = APP_LABEL

    @service_method(read_only=False, since="0.1.0")
    def start(
        self,
        *,
        actor: Any,
        chart_id: UUID,
        kind: str,
        reference_date: date | None = None,
        encounter_id: UUID | None = None,
        lactating: bool = False,
        idempotency_key: str,
    ) -> SurveyInfo:
        """Start a draft survey of the chart's patient: a 24-hour recall, a habitual day or a frequency questionnaire.

        The sex, the age and the life stage (an active pregnancy, or ``lactating``) are photographed for the DRI.
        Autorização: alteração no espaço **e** no prontuário; com ``encounter_id``, leitura do atendimento.
        Erros: NotFound; Forbidden("chart_read_only"); Forbidden; InvalidInput em ``kind``, ``reference_date`` ou
        ``lactating`` (só de paciente do sexo feminino, sem gestação ativa).
        Efeitos: grava o rascunho com o código da sequência; a mesma chave do mesmo ator devolve o já criado.
        """
        from django.utils import timezone

        from applications.med_patients.service_api import PatientService
        from applications.med_records.service_api import RecordsService
        from skeleton.service_api.sequences import SequenceService

        from .assessments import age_of
        from .models import DietarySurvey
        from .registration import SURVEY_SEQUENCE

        _check_survey_details(actor, kind=kind, reference_date=reference_date, lactating=lactating)
        key = common.key(idempotency_key)
        container, chart = policies.require_clinical_create(DietarySurvey, actor=actor, chart_id=chart_id)
        sysid = common.deterministic_id("survey", actor, key)
        existing = DietarySurvey.objects.filter(pk=sysid).first()
        if existing is not None:
            return _survey_info(actor, existing)
        encounter = None
        if encounter_id is not None:
            encounter = RecordsService().encounter(actor=actor, encounter_id=encounter_id).header
            if encounter.chart_id != chart.sysid:
                raise NotFound()
        patient = PatientService().get(actor=actor, patient_id=chart.patient_id)
        now = timezone.now()
        _days, months = age_of(patient.birth_date, common.day_of(actor, now)) if patient.birth_date else (0, 0)
        sex = patient.sex if patient.sex in ("male", "female") else "unknown"
        stage = _life_stage(sex=sex, pregnant=_active_pregnancy_id(actor, chart.sysid) is not None, lactating=lactating)
        row = DietarySurvey(
            sysid=sysid,
            organization_id=container.organization_id,
            workspace=container,
            chart_id=chart.sysid,
            archive_id=chart.archive_id,
            patient_id=chart.patient_id,
            code=SequenceService().next_number(actor=actor, key=SURVEY_SEQUENCE).formatted,
            kind=kind,
            surveyed_at=now,
            reference_date=reference_date,
            author_id=actor.pk,
            encounter_id=encounter.sysid if encounter else None,
            sex=sex,
            age_months=months,
            life_stage=stage,
        )
        row.save()
        _touch_profile(actor, chart.sysid, now)
        return _survey_info(actor, row)

    @service_method(read_only=True, since="0.1.0")
    def survey(self, *, actor: Any, survey_id: UUID) -> SurveyInfo:
        """One survey with its items and daily totals; the read goes to the chart's trail.

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound.
        Efeitos: grava a leitura na trilha do prontuário (janela de 5 minutos do Core).
        """
        from applications.med_records.service_api import RecordsService

        from .models import DietarySurvey

        row = policies.clinical_row(DietarySurvey, actor=actor, row_id=survey_id, field="survey_id")
        RecordsService().record_read(
            actor=actor,
            chart_id=row.chart_id,
            target_app=APP_LABEL,
            target_table="med_nutrition.dietarysurvey",
            target_id=row.pk,
            via="page_med_nutrition_survey",
        )
        return _survey_info(actor, row)

    @service_method(read_only=True, since="0.1.0")
    def surveys(self, *, actor: Any, chart_id: UUID) -> tuple[SurveyHeader, ...]:
        """The surveys of the chart, newest first (the last 200), with the daily energy.

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: nenhum.
        """
        from .models import DietarySurvey

        policies.require_workspace(actor)
        rows = policies.clinical_queryset(DietarySurvey, actor=actor, action="read", chart_id=chart_id)
        return tuple(_survey_header(row) for row in rows.order_by("-surveyed_at", "sysid")[:200])

    @service_method(read_only=False, since="0.4.0")
    def update_details(
        self,
        *,
        actor: Any,
        survey_id: UUID,
        kind: str,
        reference_date: date | None,
        lactating: bool = False,
        expected_revision: int,
    ) -> SurveyInfo:
        """Change what the actor's draft reports: the kind, the day and whether the person is breastfeeding.

        The items stay. A frequency questionnaire counts its items by period, so a draft with items keeps
        its side: it does not become one, nor stops being one.
        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput em ``kind``, ``reference_date`` ou ``lactating`` como em
        ``start``; Conflict("final") ou Conflict("stale_revision").
        Efeitos: grava o que mudou.
        """
        from .models import DietarySurveyItem

        _check_survey_details(actor, kind=kind, reference_date=reference_date, lactating=lactating)
        row = _own_survey(actor, survey_id, expected_revision)
        if (kind == "ffq") != (row.kind == "ffq") and DietarySurveyItem.objects.filter(survey=row).exists():
            raise InvalidInput(
                {
                    "kind": [
                        gettext("O questionário de frequência conta por período: retire os alimentos antes de trocar.")
                    ]
                }
            )
        stage = _life_stage(sex=row.sex, pregnant=row.life_stage == "pregnancy", lactating=lactating)
        common.apply_changes(row, {"kind": kind, "reference_date": reference_date, "life_stage": stage})
        return _survey_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def add_item(self, *, actor: Any, survey_id: UUID, data: SurveyItemInput, expected_revision: int) -> SurveyInfo:
        """Add a food to the actor's draft, photographing its name, table version, nutrients and measure (RN-05).

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho; leitura da biblioteca de
        alimentos.
        Erros: NotFound; Forbidden; InvalidInput em ``food_ref``, ``quantity``, ``measure``, ``meal``, ``times`` ou
        ``period``; Conflict("full") acima de 300 itens; Conflict("final") ou Conflict("stale_revision").
        Efeitos: grava o item e recalcula os totais do dia a partir das fotografias.
        """
        from .calc.intake import item_grams
        from .models import DietarySurveyItem
        from .surveys import next_position, refresh_totals

        row = _own_survey(actor, survey_id, expected_revision)
        clean = _clean_item(data, row.kind)
        if DietarySurveyItem.objects.filter(survey=row).count() >= SURVEY_ITEM_LIMIT:
            raise Conflict("full", gettext("O inquérito chegou ao limite de 300 itens."))
        vector = _food_vector(actor, clean.food_ref)
        measure = _measure(vector, clean.measure)
        grams = item_grams(clean.quantity, measure.grams if measure else None)
        DietarySurveyItem(
            organization_id=row.organization_id,
            survey=row,
            position=next_position(row),
            meal=clean.meal,
            food_ref=vector.ref,
            food_name=vector.name,
            source_code=vector.source_code,
            source_version=vector.source_version,
            nutrients_per_100g={code: str(value) for code, value in vector.nutrients},
            measure_key=clean.measure,
            measure_label=measure.label if measure else "",
            measure_grams=measure.grams if measure else None,
            quantity=clean.quantity,
            grams=grams,
            times=clean.times,
            period=clean.period,
        ).save()
        refresh_totals(row)
        return _survey_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def update_item(
        self, *, actor: Any, survey_id: UUID, item_id: UUID, data: SurveyItemInput, expected_revision: int
    ) -> SurveyInfo:
        """Change the amount, the measure, the meal or the frequency of an item; the food photograph is kept.

        To change the food, use ``replace_item``. A new measure is read from the food library.
        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound (inclusive item de outro inquérito); Forbidden; InvalidInput como em ``add_item`` e em
        ``food_ref`` para outro alimento; Conflict("final") ou Conflict("stale_revision").
        Efeitos: altera o item e recalcula os totais.
        """
        from .calc.intake import item_grams
        from .models import DietarySurveyItem
        from .surveys import refresh_totals

        row = _own_survey(actor, survey_id, expected_revision)
        clean = _clean_item(data, row.kind)
        item = (
            policies.child_queryset(DietarySurveyItem, actor=actor, action="update", field="survey", parents=[row.pk])
            .filter(pk=as_uuid(item_id, field="item_id"))
            .first()
        )
        if item is None:
            raise NotFound()
        if clean.food_ref != item.food_ref:
            raise InvalidInput({"food_ref": [gettext("Use a troca de alimento para pôr outro no lugar.")]})
        label, measure_grams = item.measure_label, item.measure_grams
        if clean.measure != item.measure_key:
            measure = _measure(_food_vector(actor, item.food_ref), clean.measure)
            label, measure_grams = (measure.label, measure.grams) if measure else ("", None)
        grams = item_grams(clean.quantity, measure_grams)
        common.apply_changes(
            item,
            {
                "meal": clean.meal,
                "measure_key": clean.measure,
                "measure_label": label,
                "measure_grams": measure_grams,
                "quantity": clean.quantity,
                "grams": grams,
                "times": clean.times,
                "period": clean.period,
            },
        )
        refresh_totals(row)
        return _survey_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def remove_item(self, *, actor: Any, survey_id: UUID, item_id: UUID, expected_revision: int) -> SurveyInfo:
        """Remove an item of the actor's draft (logical deletion) and recompute the totals.

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; Conflict("final") ou Conflict("stale_revision").
        Efeitos: exclusão lógica do item e totais recalculados.
        """
        from .models import DietarySurveyItem
        from .surveys import refresh_totals

        row = _own_survey(actor, survey_id, expected_revision)
        item = (
            policies.child_queryset(DietarySurveyItem, actor=actor, action="update", field="survey", parents=[row.pk])
            .filter(pk=as_uuid(item_id, field="item_id"))
            .first()
        )
        if item is None:
            raise NotFound()
        item.delete()
        refresh_totals(row)
        return _survey_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def finalize(self, *, actor: Any, survey_id: UUID, note: str = "", expected_revision: int) -> SurveyInfo:
        """Finalize and seal the actor's draft with its items (RN-12); ``note`` is the professional's remark.

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput em ``note`` acima de 2000 caracteres; Conflict("empty") sem
        itens; Conflict("final") ou Conflict("stale_revision").
        Efeitos: sela o inquérito (itens fotografados no selo) e atualiza o último registro do Nutri no prontuário.
        """
        from django.utils import timezone

        from skeleton.records.sealing import seal_record

        from .models import DietarySurvey, DietarySurveyItem
        from .surveys import seal_payload

        if not isinstance(note, str) or len(note) > TEXT_LIMIT:
            raise InvalidInput({"note": [gettext("Use até 2000 caracteres.")]})
        row = _own_survey(actor, survey_id, expected_revision)
        if not DietarySurveyItem.objects.filter(survey=row).exists():
            raise Conflict("empty", gettext("Inclua ao menos um alimento antes de finalizar."))
        common.apply_changes(row, {"status": DietarySurvey.Status.FINAL, "note": note.strip()})
        current = DietarySurvey.objects.get(pk=row.pk)
        sealed = seal_record(current, user=actor, expected_revision=current.revision, extra=seal_payload(current))
        _touch_profile(actor, sealed.chart_id, timezone.now())
        return _survey_info(actor, sealed)

    @service_method(read_only=True, since="0.1.0")
    def adequacy(self, *, actor: Any, survey_id: UUID) -> tuple[DriComparisonInfo, ...]:
        """The daily totals against the DRI of the photographed sex, age and life stage (RF-08).

        A nutrient whose total is unknown or incomplete is never a deficit; where only the AI exists, the status
        does not diagnose. The DRI values are not checked against the original tables yet (``checked``).
        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound.
        Efeitos: nenhum.
        """
        from applications.med_foods.service_api import round_output

        from .calc import dri
        from .models import DietarySurvey

        row = policies.clinical_row(DietarySurvey, actor=actor, row_id=survey_id, field="survey_id")
        totals = {code: Decimal(value) for code, value in row.totals.items()}
        found = dri.compare(
            totals, sex=row.sex, age_months=row.age_months, stage=row.life_stage, incomplete=row.incomplete
        )
        return tuple(
            DriComparisonInfo(
                item.nutrient,
                round_output(item.nutrient, item.intake) if item.intake is not None else None,
                item.reference.ear if item.reference else None,
                item.reference.rda if item.reference else None,
                item.reference.ai if item.reference else None,
                item.reference.ul if item.reference else None,
                item.reference.cdrr if item.reference else None,
                item.status,
                item.percent,
                item.reference.source if item.reference else "",
                dri.CHECKED,
            )
            for item in found
        )


# ============================================================================ meal plans (#33 to #38)

PLAN_MEAL_LIMIT = 12
PLAN_ITEM_LIMIT = 40
SUBSTITUTE_LIMIT = 6
MACRO_CODES = ("protein_g", "carbohydrate_g", "lipid_g")


@dataclass(frozen=True, slots=True)
class PlanItemInput:
    """A food of a meal (or a substitute): ``measure`` is ``""`` (grams), ``"serving"`` or a household measure sysid."""

    food_ref: str
    quantity: Decimal
    measure: str = ""
    note: str = ""


@dataclass(frozen=True, slots=True)
class SubstituteInfo:
    sysid: UUID
    basis: str
    food_ref: str
    food_name: str
    source_code: str
    source_version: str
    measure_label: str
    measure_grams: Decimal | None
    quantity: Decimal
    grams: Decimal
    energy_kcal: Decimal | None


@dataclass(frozen=True, slots=True)
class PlanItemInfo:
    sysid: UUID
    meal_id: UUID
    position: int
    food_ref: str
    food_name: str
    source_code: str
    source_version: str
    group_code: str
    measure_key: str
    measure_label: str
    measure_grams: Decimal | None
    quantity: Decimal
    grams: Decimal
    energy_kcal: Decimal | None
    note: str
    source_mismatch: bool
    substitutes: tuple[SubstituteInfo, ...]


@dataclass(frozen=True, slots=True)
class MealInfo:
    sysid: UUID
    label: str
    time: str  # "HH:MM" or ""
    position: int
    free_text: str
    items: tuple[PlanItemInfo, ...]


@dataclass(frozen=True, slots=True)
class PlanHeader:
    sysid: UUID
    code: str
    chart_id: UUID
    patient_id: UUID
    title: str
    kind: str
    status: str
    author_id: UUID
    created_at: datetime
    starts_on: date | None
    ends_on: date | None
    revision: int
    target_kcal: int | None = None
    supersedes_id: UUID | None = None
    document_id: UUID | None = None
    delivered_at: datetime | None = None
    delivered_via: str = ""  # "portal", "print" or "" when never handed over


@dataclass(frozen=True, slots=True)
class PlanUseInfo:
    """How a plan stands among the plans of its chart (#105): ``state`` is a code of ``med_nutrition.plan_use``.

    ``current`` is the plan in force and ``replaced_by`` the one that took the place of a superseded plan.
    For a draft, ``becomes`` is its state once finalized today and ``leaving`` the plan it takes the place of."""

    state: str
    current: PlanHeader | None = None
    replaced_by: PlanHeader | None = None
    becomes: str = ""
    leaving: PlanHeader | None = None


@dataclass(frozen=True, slots=True)
class ShoppingLineInfo:
    """A food to buy: grams rounded up to the gram; the household measure when the plan uses only one."""

    ref: str
    name: str
    grams: Decimal
    measure_label: str
    measure_count: Decimal | None
    from_recipe: bool


@dataclass(frozen=True, slots=True)
class ShoppingGroupInfo:
    code: str
    name: str
    lines: tuple[ShoppingLineInfo, ...]


@dataclass(frozen=True, slots=True)
class ShoppingListInfo:
    """The shopping list of a final plan for ``days`` days (RF-22). ``missing_recipes``: recipes that no longer
    open (one line by name); ``changed_recipes``: recipes changed since they entered the plan (opened as they
    are now)."""

    header: PlanHeader
    days: int
    groups: tuple[ShoppingGroupInfo, ...]
    missing_recipes: tuple[str, ...]
    changed_recipes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PortalPlanSummary:
    """A plan the person of the portal reads. ``patient_name`` comes only when the person reads the plans of
    more than one patient; ``has_foods`` says whether there is a shopping list."""

    sysid: UUID
    patient_name: str
    author: str
    ends_on: date | None
    has_foods: bool


@dataclass(frozen=True, slots=True)
class PortalPlanItemInfo:
    """A food as the patient reads it: "2 Fatia (50 g)", and what may take its place."""

    food_name: str
    amount: str
    note: str
    swaps: tuple[tuple[str, str], ...]  # (food, amount)


@dataclass(frozen=True, slots=True)
class PortalMealInfo:
    label: str
    time: str  # "07:30", or "" without one
    free_text: str
    items: tuple[PortalPlanItemInfo, ...]


@dataclass(frozen=True, slots=True)
class PortalPlanInfo:
    """What the patient reads of a plan: no target, total, alert, seal, title, code or internal note."""

    header: PortalPlanSummary
    meals: tuple[PortalMealInfo, ...]
    guidance: str


@dataclass(frozen=True, slots=True)
class PortalShoppingInfo:
    header: PortalPlanSummary
    days: int
    groups: tuple[ShoppingGroupInfo, ...]


@dataclass(frozen=True, slots=True)
class PlanInfo:
    header: PlanHeader
    food_source_code: str
    food_source_version: str
    target_kcal: int | None
    target_macros: tuple[tuple[str, int], ...]
    energy_assessment_id: UUID | None
    internal_note: str
    patient_guidance: str
    origin: str
    supersedes_id: UUID | None
    template_id: UUID | None
    sex: str
    age_months: int
    life_stage: str
    acknowledged_alerts: tuple[str, ...]
    meals: tuple[MealInfo, ...]
    sealed: bool
    seal_digest: str
    writable: bool
    document_id: UUID | None
    training_phase_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class MealTotalsInfo:
    meal_id: UUID
    label: str
    values: tuple[tuple[str, Decimal], ...]
    incomplete: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PlanTotalsInfo:
    """Totals unrounded; ``target_percent`` and ``energy_share`` already rounded to 1 decimal."""

    meals: tuple[MealTotalsInfo, ...]
    day: tuple[tuple[str, Decimal], ...]
    incomplete: tuple[str, ...]
    target_percent: tuple[tuple[str, Decimal], ...]
    energy_share: tuple[tuple[str, Decimal], ...]
    dri: tuple[DriComparisonInfo, ...]


@dataclass(frozen=True, slots=True)
class PlanAlertInfo:
    code: str
    kind: str
    group: str
    group_label: str
    item_id: UUID
    meal_label: str
    food_name: str
    cause: str
    serious: bool


@dataclass(frozen=True, slots=True)
class SourceChangeItem:
    item_id: UUID
    food_name: str
    new_ref: str
    new_name: str


@dataclass(frozen=True, slots=True)
class SourceChangeReport:
    """What a change of the food table does: items with an equivalent and items without one (RN-05)."""

    food_source_code: str
    food_source_version: str
    matched: tuple[SourceChangeItem, ...]
    unmatched: tuple[SourceChangeItem, ...]
    unchanged: int
    applied: bool
    revision: int
    # Energy of the day before and after the change; ``None`` without a food with energy.
    kcal_before: Decimal | None = None
    kcal_after: Decimal | None = None


@dataclass(frozen=True, slots=True)
class SubstituteOption:
    ref: str
    name: str
    measure_key: str
    measure_label: str
    measure_grams: Decimal | None
    quantity: Decimal
    grams: Decimal
    kcal: Decimal
    diff_kcal: Decimal
    # The food has something the patient avoids (only in a search by name, where the professional asked for it).
    alert: bool = False


@dataclass(frozen=True, slots=True)
class SubstituteSearch:
    """What may take the place of a food: ``hidden`` foods of the group left out by allergy, intolerance or
    restriction."""

    options: tuple[SubstituteOption, ...]
    hidden: int


def _energy(row: Any) -> Decimal | None:
    value = row.nutrients_per_100g.get("energy_kcal")
    return Decimal(value) * Decimal(row.grams) / 100 if value is not None else None


def _plan_header(row: Any) -> PlanHeader:
    return PlanHeader(
        row.pk,
        row.code,
        row.chart_id,
        row.patient_id,
        row.title,
        row.kind,
        row.status,
        row.author_id,
        row.created_at,
        row.starts_on,
        row.ends_on,
        row.revision,
        row.target_kcal,
        row.supersedes_id,
        row.document_id,
        row.delivered_at,
        row.delivered_via,
    )


def _plan_info(actor: Any, row: Any) -> PlanInfo:
    """The plan with its children. ``row`` is already authorized by the conjunction and the children derive
    from it, so they are read by the plan (one query per table) instead of authorizing each table again."""
    from .plans import items_of as plan_items
    from .plans import meals_of, substitutes_of

    meals = meals_of(row)
    items = plan_items(row)
    substitutes = substitutes_of(row)
    by_item: dict[Any, list[SubstituteInfo]] = {}
    for sub in substitutes:
        by_item.setdefault(sub.item_id, []).append(
            SubstituteInfo(
                sub.pk,
                sub.basis,
                sub.food_ref,
                sub.food_name,
                sub.source_code,
                sub.source_version,
                sub.measure_label,
                sub.measure_grams,
                sub.quantity,
                sub.grams,
                _energy(sub),
            )
        )
    by_meal: dict[Any, list[PlanItemInfo]] = {}
    for item in items:
        by_meal.setdefault(item.meal_id, []).append(
            PlanItemInfo(
                item.pk,
                item.meal_id,
                item.position,
                item.food_ref,
                item.food_name,
                item.source_code,
                item.source_version,
                item.group_code,
                item.measure_key,
                item.measure_label,
                item.measure_grams,
                item.quantity,
                item.grams,
                _energy(item),
                item.note,
                item.source_mismatch,
                tuple(by_item.get(item.pk, ())),
            )
        )
    return PlanInfo(
        _plan_header(row),
        row.food_source_code,
        row.food_source_version,
        row.target_kcal,
        tuple(sorted((key, int(value)) for key, value in row.target_macros.items())),
        row.energy_assessment_id,
        row.internal_note,
        row.patient_guidance,
        row.origin,
        row.supersedes_id,
        row.template_id,
        row.sex,
        row.age_months,
        row.life_stage,
        tuple(row.acknowledged_alerts),
        tuple(
            MealInfo(
                meal.pk,
                meal.label,
                meal.time.strftime("%H:%M") if meal.time else "",
                meal.position,
                meal.free_text,
                tuple(by_meal.get(meal.pk, ())),
            )
            for meal in meals
        ),
        row.sealed_at is not None,
        row.seal_digest,
        row.sealed_at is None and row.author_id == actor.pk,
        row.document_id,
        row.training_phase_id,
    )


def _own_plan(actor: Any, plan_id: object, expected_revision: object) -> Any:
    """The actor's own draft plan, locked, with CAS: ``Conflict("final")`` once finalized, ``Forbidden`` for others."""
    from .models import MealPlan

    row = policies.clinical_row(MealPlan, actor=actor, row_id=plan_id, field="plan_id", write=True, lock=True)
    if row.sealed_at is not None:
        raise Conflict("final", gettext("O plano já foi finalizado: corrija com um plano novo a partir dele."))
    if row.author_id != actor.pk:
        raise Forbidden(gettext("Só quem iniciou o plano o altera."))
    common.check_revision(row, expected_revision)
    return row


def _plan_meal(actor: Any, row: Any, meal_id: object) -> Any:
    from .models import Meal

    # ``row`` is the actor's own draft, authorized for update by the conjunction: its meals derive from it.
    meal = Meal.objects.filter(plan=row, pk=as_uuid(meal_id, field="meal_id")).first()
    if meal is None:
        raise NotFound()
    return meal


def _plan_item(actor: Any, row: Any, item_id: object) -> Any:
    from .models import MealItem

    item = MealItem.objects.filter(plan=row, pk=as_uuid(item_id, field="item_id")).first()
    if item is None:
        raise NotFound()
    return item


def _clean_plan_item(data: object) -> PlanItemInput:
    if not isinstance(data, PlanItemInput):
        raise InvalidInput({"data": [gettext("Informe o alimento.")]})
    errors: dict[str, list[str]] = {}
    try:
        quantity = Decimal(str(data.quantity))
        if not quantity.is_finite() or not Decimal(0) < quantity <= Decimal(5000) or quantity.as_tuple().exponent < -3:
            raise ValueError
    except (ValueError, ArithmeticError):
        errors["quantity"] = [gettext("Use uma quantidade maior que zero.")]
        quantity = Decimal(0)
    if not isinstance(data.measure, str) or len(data.measure) > 40:
        errors["measure"] = [gettext("Medida inválida.")]
    if not isinstance(data.note, str) or len(data.note) > 200:
        errors["note"] = [gettext("Use até 200 caracteres.")]
    if errors:
        raise InvalidInput(errors)
    return PlanItemInput(data.food_ref, quantity, data.measure, data.note.strip())


def _photograph(actor: Any, row: Any, data: PlanItemInput) -> dict[str, Any]:
    """The photograph of a food for an item or a substitute: one read of that food's vector (RNF-12)."""
    from .calc.intake import item_grams

    vector = _food_vector(actor, data.food_ref)
    if (
        row.food_source_code
        and not vector.source_code == "custom"
        and (vector.source_code, vector.source_version) != (row.food_source_code, row.food_source_version)
    ):
        raise InvalidInput({"food_ref": [gettext("O alimento é de outra tabela que a do plano.")]})
    measure = _measure(vector, data.measure)
    grams = item_grams(data.quantity, measure.grams if measure else None)
    return {
        "food_ref": vector.ref,
        "food_name": vector.name,
        "source_code": vector.source_code,
        "source_version": vector.source_version,
        "nutrients_per_100g": {code: str(value) for code, value in vector.nutrients},
        "measure_key": data.measure,
        "measure_label": measure.label if measure else "",
        "measure_grams": measure.grams if measure else None,
        "quantity": data.quantity,
        "grams": grams,
        "_group_code": vector.group_code,
    }


def _clean_targets(target_kcal: object, target_macros: object) -> tuple[int | None, dict[str, int]]:
    if target_kcal is not None and (type(target_kcal) is not int or not 300 <= target_kcal <= 10000):
        raise InvalidInput({"target_kcal": [gettext("Use de 300 a 10.000 kcal.")]})
    if not isinstance(target_macros, tuple):
        raise InvalidInput({"target_macros": [gettext("Use proteína, carboidrato e lipídio em gramas.")]})
    macros = dict(target_macros)
    if set(macros) - set(MACRO_CODES) or any(
        type(value) is not int or not 0 <= value <= 2000 for value in macros.values()
    ):
        raise InvalidInput({"target_macros": [gettext("Use proteína, carboidrato e lipídio em gramas.")]})
    return target_kcal, macros


def _current_source(actor: Any, code: str) -> tuple[str, str]:
    from applications.med_foods.service_api import FoodService

    if code == "":
        return "", ""
    for source in FoodService().sources(actor=actor):
        if source.code == code and source.is_current:
            return source.code, source.version
    raise InvalidInput({"food_source": [gettext("Tabela de alimentos não carregada.")]})


def _alert_inputs(actor: Any, row: Any) -> dict[str, Any]:
    """What the patient avoids, as ``calc.meals`` takes it: restrictions, active allergies and intolerances."""
    from applications.med_records.service_api import RecordsService

    profile = policies.clinical_queryset(NutritionProfile, actor=actor, action="read", chart_id=row.chart_id).first()
    restrictions = tuple(profile.restrictions) if profile is not None else ()
    allergies = tuple(
        (item.substance, item.severity)
        for item in RecordsService().allergies(actor=actor, chart_id=row.chart_id)
        if item.status == "active"
    )
    return {
        "restrictions": restrictions,
        "allergies": allergies,
        "intolerances": profile.intolerances if profile is not None else "",
    }


def _plan_alerts(actor: Any, row: Any) -> tuple[PlanAlertInfo, ...]:
    from .calc.meals import alerts, allergen_groups
    from .plans import snapshot

    labels = {group.code: group.label for group in allergen_groups()}
    return tuple(
        PlanAlertInfo(
            alert.code,
            alert.kind,
            alert.group,
            labels.get(alert.group, alert.cause),
            UUID(alert.item_key),
            alert.meal_label,
            alert.food_name,
            alert.cause,
            alert.serious,
        )
        for alert in alerts(snapshot(row), **_alert_inputs(actor, row))
    )


def _shopping_days(days: object) -> None:
    from .calc.shopping import MAX_DAYS

    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_DAYS:
        raise InvalidInput(
            {"days": [gettext("Informe de 1 a %(max)s dias.") % {"max": MAX_DAYS}]},
            gettext("Verifique os campos informados."),
        )


def _shopping_sources(actor: Any, rows: Iterable[Any]) -> tuple[dict[str, Any], dict[str, str], tuple[str, ...]]:
    """What the food library says of the plan's items: the recipes opened as they are now, the names of the
    groups and the names of the recipes that changed since they entered the plan."""
    from applications.med_foods.service_api import FoodService

    from .calc.shopping import ShoppingItem, ShoppingRecipe

    foods = FoodService()
    recipes: dict[str, ShoppingRecipe] = {}
    changed: list[str] = []
    recipe_infos: dict[str, Any] = {}
    for item in rows:
        if not item.food_ref.startswith("r:") or item.food_ref in recipe_infos:
            continue
        try:
            recipe_infos[item.food_ref] = foods.recipe(actor=actor, recipe_id=UUID(item.food_ref[2:]))
        except (NotFound, ValueError):
            recipe_infos[item.food_ref] = None
    ingredient_refs = tuple(
        dict.fromkeys(part.ref for info in recipe_infos.values() if info is not None for part in info.items)
    )
    ingredient_groups: dict[str, str] = {}
    if ingredient_refs:
        try:
            vectors = foods.food_vectors(actor=actor, refs=ingredient_refs)
        except NotFound:
            vectors = ()
        ingredient_groups = {vector.ref: vector.group_code for vector in vectors}
    for item in rows:
        info = recipe_infos.get(item.food_ref)
        if info is None or not info.items:
            continue
        if item.source_version != f"recipe-r{info.revision}" and item.food_name not in changed:
            changed.append(item.food_name)
        yield_grams = info.totals.yield_grams if info.totals is not None else sum(p.grams for p in info.items)
        recipes[item.food_ref] = ShoppingRecipe(
            yield_grams,
            tuple(
                ShoppingItem(part.ref, part.name, ingredient_groups.get(part.ref, ""), part.grams)
                for part in info.items
            ),
        )
    return recipes, {group.code: group.name for group in foods.groups(actor=actor)}, tuple(changed)


def _shopping_groups(
    rows: Iterable[Any], *, days: int, recipes: dict[str, Any], groups: dict[str, str]
) -> tuple[tuple[ShoppingGroupInfo, ...], tuple[str, ...]]:
    """The lines to buy by food group, and the recipes that did not open."""
    from .calc.shopping import ShoppingError, ShoppingItem, shopping_list

    try:
        result = shopping_list(
            (
                ShoppingItem(
                    item.food_ref,
                    item.food_name,
                    item.group_code,
                    item.grams,
                    item.measure_label if item.measure_grams else "",
                    item.measure_grams,
                )
                for item in rows
            ),
            days=days,
            recipes=recipes,
            group_order=tuple(groups),
        )
    except ShoppingError as error:  # pragma: no cover - the plan's grams are checked when the item is saved
        raise InvalidInput({str(error): [gettext("Valor inválido.")]}, gettext("Valor inválido.")) from error
    return (
        tuple(
            ShoppingGroupInfo(
                group.group_code,
                groups.get(group.group_code, ""),
                tuple(
                    ShoppingLineInfo(
                        line.ref, line.name, line.grams, line.measure_label, line.measure_count, line.from_recipe
                    )
                    for line in group.lines
                ),
            )
            for group in result.groups
        ),
        result.missing_recipes,
    )


class PlanService(ServiceAPI):
    """Meal plans (RF-16 to RF-23, RF-37): meals with photographed items, totals, substitutes, alerts and the
    document of the chart. Every change of a plan or of its children uses the plan's revision as CAS."""

    app_label = APP_LABEL

    @service_method(read_only=False, since="0.1.0")
    def draft(
        self,
        *,
        actor: Any,
        chart_id: UUID,
        kind: str = "calculated",
        title: str = "",
        food_source: str = "",
        energy_assessment_id: UUID | None = None,
        target_kcal: int | None = None,
        target_macros: tuple[tuple[str, int], ...] = (),
        starts_on: date | None = None,
        ends_on: date | None = None,
        template_id: UUID | None = None,
        idempotency_key: str,
        training_phase_id: UUID | None = None,
        from_plan_id: UUID | None = None,
    ) -> PlanInfo:
        """Start a draft plan of the chart's patient: calculated or free, on a food table (``taco``, ``pof`` or ``""``
        for any), with targets copied from an energy assessment of the chart or typed, optionally from a template.

        With ``from_plan_id`` (since 0.4.0) the draft starts with the meals, foods and substitutes of a finalized
        plan of the same chart, on that plan's kind and table; the targets, the dates, the notes and the guidance
        are not copied.

        Autorização: alteração no espaço **e** no prontuário; leitura da biblioteca de alimentos para a tabela e o
        modelo.
        With ``training_phase_id`` (#95) the plan is linked to a phase of a periodization of the same chart.
        Erros: NotFound (prontuário, gasto energético de outro prontuário, modelo ilegível, fase ou plano de outro
        prontuário); Forbidden; Conflict("draft") quando o plano de partida não está finalizado;
        InvalidInput em ``kind``, ``title``, ``food_source``, ``target_kcal``, ``target_macros`` ou ``ends_on``.
        Efeitos: grava o rascunho com o código da sequência; de um modelo, as refeições e os itens fotografados
        de novo (os alimentos que não existem mais ficam de fora). A mesma chave devolve o já criado.
        """
        from django.utils import timezone

        from applications.med_patients.service_api import PatientService
        from skeleton.service_api.sequences import SequenceService

        from .assessments import age_of
        from .models import Assessment, EnergyAssessment, MealPlan
        from .registration import PLAN_SEQUENCE

        if kind not in MealPlan.Kind.values:
            raise InvalidInput({"kind": [gettext("Escolha calculado ou livre.")]})
        if not isinstance(title, str) or len(title) > 120:
            raise InvalidInput({"title": [gettext("Use até 120 caracteres.")]})
        if starts_on and ends_on and ends_on < starts_on:
            raise InvalidInput({"ends_on": [gettext("O fim vem depois do início.")]})
        target_kcal, macros = _clean_targets(target_kcal, target_macros)
        key = common.key(idempotency_key)
        container, chart = policies.require_clinical_create(MealPlan, actor=actor, chart_id=chart_id)
        sysid = common.deterministic_id("plan", actor, key)
        existing = MealPlan.objects.filter(pk=sysid).first()
        if existing is not None:
            return _plan_info(actor, existing)
        start = None
        if from_plan_id is not None:
            if template_id is not None:
                raise InvalidInput({"template_id": [gettext("Comece do plano ou do modelo, não dos dois.")]})
            start = policies.clinical_row(MealPlan, actor=actor, row_id=from_plan_id, field="from_plan_id")
            if start.chart_id != chart.sysid:
                raise NotFound()
            if start.sealed_at is None:
                raise Conflict("draft", gettext("Só um plano finalizado serve de partida."))
            kind = start.kind
            source_code, source_version = start.food_source_code, start.food_source_version
        elif kind == "calculated":
            source_code, source_version = _current_source(actor, food_source)
        else:
            source_code, source_version = "", ""
        energy = None
        if energy_assessment_id is not None:
            assessments = policies.clinical_queryset(Assessment, actor=actor, action="read", chart_id=chart.sysid)
            energy = (
                policies.child_queryset(
                    EnergyAssessment,
                    actor=actor,
                    action="read",
                    field="assessment",
                    parents=assessments.values_list("pk", flat=True),
                )
                .filter(pk=as_uuid(energy_assessment_id, field="energy_assessment_id"))
                .first()
            )
            if energy is None:
                raise NotFound()
            target_kcal = target_kcal or energy.target_kcal or energy.tee_kcal
            macros = macros or {name: int(value) for name, value in energy.target_macros.items()}
        template = None
        if template_id is not None:
            template = _readable_templates(actor).filter(pk=as_uuid(template_id, field="template_id")).first()
            if template is None:
                raise NotFound()
        phase = _phase_of_chart(actor, training_phase_id, chart.sysid)
        patient = PatientService().get(actor=actor, patient_id=chart.patient_id)
        _days, months = age_of(patient.birth_date, common.today(actor)) if patient.birth_date else (0, 0)
        row = MealPlan(
            sysid=sysid,
            organization_id=container.organization_id,
            workspace=container,
            chart_id=chart.sysid,
            archive_id=chart.archive_id,
            patient_id=chart.patient_id,
            code=SequenceService().next_number(actor=actor, key=PLAN_SEQUENCE).formatted,
            title=title.strip(),
            kind=kind,
            food_source_code=source_code,
            food_source_version=source_version,
            target_kcal=target_kcal,
            target_macros=macros,
            energy_assessment=energy,
            training_phase=phase,
            starts_on=starts_on,
            ends_on=ends_on,
            author_id=actor.pk,
            template=template,
            origin=MealPlan.Origin.TEMPLATE if template else MealPlan.Origin.MANUAL,
            sex=patient.sex if patient.sex in ("male", "female") else "unknown",
            age_months=months,
            life_stage="pregnancy" if _active_pregnancy_id(actor, chart.sysid) is not None else "",
        )
        row.save()
        if template is not None:
            _apply_template(actor, row, template)
        if start is not None:
            from .plans import copy_children

            copy_children(start, row)
        _touch_profile(actor, chart.sysid, timezone.now())
        return _plan_info(actor, row)

    @service_method(read_only=True, since="0.1.0")
    def plan(self, *, actor: Any, plan_id: UUID) -> PlanInfo:
        """One plan with its meals, items and substitutes; the read goes to the chart's trail.

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound.
        Efeitos: grava a leitura na trilha do prontuário (janela de 5 minutos do Core).
        """
        from applications.med_records.service_api import RecordsService

        from .models import MealPlan

        row = policies.clinical_row(MealPlan, actor=actor, row_id=plan_id, field="plan_id")
        RecordsService().record_read(
            actor=actor,
            chart_id=row.chart_id,
            target_app=APP_LABEL,
            target_table="med_nutrition.mealplan",
            target_id=row.pk,
            via="page_med_nutrition_plan",
        )
        return _plan_info(actor, row)

    @service_method(read_only=True, since="0.2.0")
    def shopping_list(self, *, actor: Any, plan_id: UUID, days: int = 7) -> ShoppingListInfo:
        """The shopping list of a final plan for ``days`` days (1 to 31), recipes opened into ingredients (RF-22).

        Autorização: leitura do espaço **e** do prontuário; a receita e os alimentos são lidos pela biblioteca.
        Erros: NotFound; InvalidInput("days"); Conflict("draft") para plano não finalizado.
        Efeitos: grava a leitura na trilha do prontuário.
        """
        from applications.med_records.service_api import RecordsService

        from .models import MealPlan
        from .plans import items_of as plan_items

        row = policies.clinical_row(MealPlan, actor=actor, row_id=plan_id, field="plan_id")
        _shopping_days(days)
        if row.sealed_at is None:
            raise Conflict("draft", gettext("Finalize o plano antes de gerar a lista de compras."))
        RecordsService().record_read(
            actor=actor,
            chart_id=row.chart_id,
            target_app=APP_LABEL,
            target_table="med_nutrition.mealplan",
            target_id=row.pk,
            via="page_med_nutrition_shopping",
        )
        items = plan_items(row)
        recipes, groups, changed = _shopping_sources(actor, items)
        found, missing = _shopping_groups(items, days=days, recipes=recipes, groups=groups)
        return ShoppingListInfo(_plan_header(row), days, found, missing, changed)

    @service_method(read_only=True, since="0.1.0")
    def plans(self, *, actor: Any, chart_id: UUID) -> tuple[PlanHeader, ...]:
        """The plans of the chart, newest first (the last 200).

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: nenhum.
        """
        from .models import MealPlan

        policies.require_workspace(actor)
        rows = policies.clinical_queryset(MealPlan, actor=actor, action="read", chart_id=chart_id)
        return tuple(_plan_header(row) for row in rows.order_by("-created_at", "sysid")[:CHART_PLANS])

    @service_method(read_only=True, since="0.4.0")
    def use(self, *, actor: Any, plan_id: UUID) -> PlanUseInfo:
        """How the plan stands among the plans of its chart: in force, future, expired, superseded and by which.

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound.
        Efeitos: nenhum.
        """
        from .models import MealPlan
        from .situation import plan_states

        row = policies.clinical_row(MealPlan, actor=actor, row_id=plan_id, field="plan_id")
        today = common.today(actor)
        plans = self.plans(actor=actor, chart_id=row.chart_id)
        states = plan_states(plans, today)
        in_force = {item.sysid for item in plans if states[item.sysid] == "current"}
        own = next((item for item in plans if item.sysid == row.pk), None) or _plan_header(row)
        state = states.get(row.pk, row.status)
        current = next((item for item in plans if item.sysid in in_force), None)
        if state == "draft":
            # The same rule, as if this draft were finalized now: nothing else tells what leaves force.
            sealed = [replace(item, status="final") if item.sysid == own.sysid else item for item in plans]
            after = plan_states(sealed, today)
            leaving = next((item for item in plans if item.sysid in in_force and after[item.sysid] != "current"), None)
            return PlanUseInfo(state, current, None, after.get(own.sysid, ""), leaving)
        replaced_by = None
        if state == "superseded":
            replaced_by = next(
                (item for item in plans if item.supersedes_id == own.sysid and item.status != "draft"), current
            )
        return PlanUseInfo(state, current, replaced_by)

    @service_method(read_only=False, since="0.1.0")
    def set_details(
        self,
        *,
        actor: Any,
        plan_id: UUID,
        title: str,
        starts_on: date | None = None,
        ends_on: date | None = None,
        internal_note: str = "",
        patient_guidance: str = "",
        expected_revision: int,
    ) -> PlanInfo:
        """Title, validity, the internal note (never shown to the patient) and the guidance to the patient.

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput em ``title``, ``ends_on``, ``internal_note`` ou ``patient_guidance``;
        Conflict("final") ou Conflict("stale_revision").
        Efeitos: grava os campos que mudaram.
        """
        errors: dict[str, list[str]] = {}
        if not isinstance(title, str) or len(title) > 120:
            errors["title"] = [gettext("Use até 120 caracteres.")]
        for name, value in (("internal_note", internal_note), ("patient_guidance", patient_guidance)):
            if not isinstance(value, str) or len(value) > TEXT_LIMIT:
                errors[name] = [gettext("Use até 2000 caracteres.")]
        if starts_on and ends_on and ends_on < starts_on:
            errors["ends_on"] = [gettext("O fim vem depois do início.")]
        if errors:
            raise InvalidInput(errors)
        row = _own_plan(actor, plan_id, expected_revision)
        changed = common.apply_changes(
            row,
            {
                "title": title.strip(),
                "starts_on": starts_on,
                "ends_on": ends_on,
                "internal_note": internal_note.strip(),
                "patient_guidance": patient_guidance.strip(),
            },
        )
        if not changed:
            from .plans import touch

            touch(row)
        return _plan_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def set_targets(
        self,
        *,
        actor: Any,
        plan_id: UUID,
        target_kcal: int | None,
        target_macros: tuple[tuple[str, int], ...] = (),
        expected_revision: int,
    ) -> PlanInfo:
        """The energy and macronutrient targets of the draft, typed.

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput em ``target_kcal`` ou ``target_macros``; Conflict("final") ou
        Conflict("stale_revision").
        Efeitos: grava as metas.
        """
        from .plans import touch

        target_kcal, macros = _clean_targets(target_kcal, target_macros)
        row = _own_plan(actor, plan_id, expected_revision)
        if not common.apply_changes(row, {"target_kcal": target_kcal, "target_macros": macros}):
            touch(row)
        return _plan_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def add_meal(
        self,
        *,
        actor: Any,
        plan_id: UUID,
        label: str,
        time: str = "",
        free_text: str = "",
        expected_revision: int,
    ) -> PlanInfo:
        """Add a meal at the end of the plan; ``free_text`` is the meal of a free plan.

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput em ``label``, ``time`` ou ``free_text``; Conflict("full") acima de
        12 refeições; Conflict("final") ou Conflict("stale_revision").
        Efeitos: grava a refeição e move a revisão do plano.
        """
        from .models import Meal
        from .plans import next_position, touch

        values = _clean_meal(label, time, free_text)
        row = _own_plan(actor, plan_id, expected_revision)
        if Meal.objects.filter(plan=row).count() >= PLAN_MEAL_LIMIT:
            raise Conflict("full", gettext("O plano chegou ao limite de 12 refeições."))
        Meal(organization_id=row.organization_id, plan=row, position=next_position(Meal, plan=row), **values).save()
        touch(row)
        return _plan_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def update_meal(
        self,
        *,
        actor: Any,
        plan_id: UUID,
        meal_id: UUID,
        label: str,
        time: str = "",
        free_text: str = "",
        expected_revision: int,
    ) -> PlanInfo:
        """Change the label, the time or the free text of a meal.

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound (inclusive refeição de outro plano); Forbidden; InvalidInput; Conflict("final") ou
        Conflict("stale_revision").
        Efeitos: grava a refeição e move a revisão do plano.
        """
        from .plans import touch

        values = _clean_meal(label, time, free_text)
        row = _own_plan(actor, plan_id, expected_revision)
        common.apply_changes(_plan_meal(actor, row, meal_id), values)
        touch(row)
        return _plan_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def remove_meal(self, *, actor: Any, plan_id: UUID, meal_id: UUID, expected_revision: int) -> PlanInfo:
        """Remove a meal with its items and substitutes (logical deletion).

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; Conflict("final") ou Conflict("stale_revision").
        Efeitos: exclusão lógica da refeição, dos itens e dos substitutos.
        """
        from .models import MealItem, MealItemSubstitute
        from .plans import touch

        row = _own_plan(actor, plan_id, expected_revision)
        meal = _plan_meal(actor, row, meal_id)
        items = list(MealItem.objects.filter(plan=row, meal=meal))
        for sub in MealItemSubstitute.objects.filter(plan=row, item__in=items):
            sub.delete()
        for item in items:
            item.delete()
        meal.delete()
        touch(row)
        return _plan_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def copy_meal(self, *, actor: Any, plan_id: UUID, meal_id: UUID, expected_revision: int) -> PlanInfo:
        """Duplicate a meal with its items and substitutes at the end of the plan (photographs as they are).

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; Conflict("full"); Conflict("final") ou Conflict("stale_revision").
        Efeitos: grava a cópia e move a revisão do plano.
        """
        from .models import Meal, MealItem, MealItemSubstitute
        from .plans import copy_item, next_position, touch

        row = _own_plan(actor, plan_id, expected_revision)
        meal = _plan_meal(actor, row, meal_id)
        if Meal.objects.filter(plan=row).count() >= PLAN_MEAL_LIMIT:
            raise Conflict("full", gettext("O plano chegou ao limite de 12 refeições."))
        copy = Meal(
            organization_id=row.organization_id,
            plan=row,
            label=meal.label,
            time=meal.time,
            position=next_position(Meal, plan=row),
            free_text=meal.free_text,
        )
        copy.save()
        items = list(MealItem.objects.filter(plan=row, meal=meal).order_by("position", "sysid"))
        substitutes = list(MealItemSubstitute.objects.filter(plan=row, item__in=items))
        for item in items:
            copy_item(item, copy, row, substitutes=[sub for sub in substitutes if sub.item_id == item.pk])
        touch(row)
        return _plan_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def add_item(
        self, *, actor: Any, plan_id: UUID, meal_id: UUID, data: PlanItemInput, expected_revision: int
    ) -> PlanInfo:
        """Add a food to a meal, photographed (RN-06); it must be of the plan's table or of the clinic's own foods.

        One read of the food's vector, whatever the size of the plan (RNF-12).
        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho; leitura da biblioteca.
        Erros: NotFound; Forbidden; InvalidInput em ``food_ref`` (inexistente ou de outra tabela), ``quantity``,
        ``measure`` ou ``note``; Conflict("free") em plano livre; Conflict("full") acima de 40 itens na refeição;
        Conflict("final") ou Conflict("stale_revision").
        Efeitos: grava o item e move a revisão do plano.
        """
        from .models import MealItem
        from .plans import next_position, touch

        clean = _clean_plan_item(data)
        row = _own_plan(actor, plan_id, expected_revision)
        if row.kind == "free":
            raise Conflict("free", gettext("O plano livre não tem itens: escreva o texto da refeição."))
        meal = _plan_meal(actor, row, meal_id)
        if MealItem.objects.filter(meal=meal).count() >= PLAN_ITEM_LIMIT:
            raise Conflict("full", gettext("A refeição chegou ao limite de 40 alimentos."))
        photo = _photograph(actor, row, clean)
        group = photo.pop("_group_code")
        MealItem(
            organization_id=row.organization_id,
            meal=meal,
            plan=row,
            position=next_position(MealItem, meal=meal),
            group_code=group,
            note=clean.note,
            **photo,
        ).save()
        touch(row)
        return _plan_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def update_item(
        self, *, actor: Any, plan_id: UUID, item_id: UUID, data: PlanItemInput, expected_revision: int
    ) -> PlanInfo:
        """Change the amount, the measure or the note of an item; the food photograph is kept.

        To change the food, remove the item and add another. A new measure is read from the food library.
        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput como em ``add_item`` e em ``food_ref`` para outro alimento;
        Conflict("final") ou Conflict("stale_revision").
        Efeitos: grava o item e move a revisão do plano.
        """
        from .calc.intake import item_grams
        from .plans import touch

        clean = _clean_plan_item(data)
        row = _own_plan(actor, plan_id, expected_revision)
        item = _plan_item(actor, row, item_id)
        if clean.food_ref != item.food_ref:
            raise InvalidInput({"food_ref": [gettext("Para trocar o alimento, retire o item e inclua outro.")]})
        label, measure_grams = item.measure_label, item.measure_grams
        if clean.measure != item.measure_key:
            measure = _measure(_food_vector(actor, item.food_ref), clean.measure)
            label, measure_grams = (measure.label, measure.grams) if measure else ("", None)
        common.apply_changes(
            item,
            {
                "measure_key": clean.measure,
                "measure_label": label,
                "measure_grams": measure_grams,
                "quantity": clean.quantity,
                "grams": item_grams(clean.quantity, measure_grams),
                "note": clean.note,
            },
        )
        touch(row)
        return _plan_info(actor, row)

    @service_method(read_only=False, since="0.4.0")
    def replace_item(
        self, *, actor: Any, plan_id: UUID, item_id: UUID, data: PlanItemInput, expected_revision: int
    ) -> PlanInfo:
        """Put another food in the place of an item, photographed like in ``add_item``; the item keeps its place.

        The substitutes were chosen for the food that leaves, so they leave with it.
        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho; leitura da biblioteca.
        Erros: NotFound; Forbidden; InvalidInput como em ``add_item`` e em ``food_ref`` para o mesmo alimento;
        Conflict("final") ou Conflict("stale_revision").
        Efeitos: grava o item, exclui logicamente os substitutos e move a revisão do plano.
        """
        from .models import MealItemSubstitute
        from .plans import touch

        clean = _clean_plan_item(data)
        row = _own_plan(actor, plan_id, expected_revision)
        item = _plan_item(actor, row, item_id)
        if clean.food_ref == item.food_ref:
            raise InvalidInput({"food_ref": [gettext("Escolha outro alimento.")]})
        photo = _photograph(actor, row, clean)
        group = photo.pop("_group_code")
        for sub in MealItemSubstitute.objects.filter(plan=row, item=item):
            sub.delete()
        common.apply_changes(item, {**photo, "group_code": group, "note": clean.note, "source_mismatch": False})
        touch(row)
        return _plan_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def remove_item(self, *, actor: Any, plan_id: UUID, item_id: UUID, expected_revision: int) -> PlanInfo:
        """Remove an item and its substitutes (logical deletion).

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; Conflict("final") ou Conflict("stale_revision").
        Efeitos: exclusão lógica e revisão do plano movida.
        """
        from .models import MealItemSubstitute
        from .plans import touch

        row = _own_plan(actor, plan_id, expected_revision)
        item = _plan_item(actor, row, item_id)
        for sub in MealItemSubstitute.objects.filter(plan=row, item=item):
            sub.delete()
        item.delete()
        touch(row)
        return _plan_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def move_item(
        self,
        *,
        actor: Any,
        plan_id: UUID,
        item_id: UUID,
        direction: str = "",
        meal_id: UUID | None = None,
        expected_revision: int,
    ) -> PlanInfo:
        """Move an item up or down in its meal (``direction``), or to the end of another meal (``meal_id``).

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput em ``direction`` (sem ``meal_id``); Conflict("final") ou
        Conflict("stale_revision").
        Efeitos: troca as posições e move a revisão do plano; no topo ou no fim, nada muda além da revisão.
        """
        from .models import MealItem
        from .plans import next_position, touch

        if meal_id is None and direction not in ("up", "down"):
            raise InvalidInput({"direction": [gettext("Use para cima ou para baixo.")]})
        row = _own_plan(actor, plan_id, expected_revision)
        item = _plan_item(actor, row, item_id)
        if meal_id is not None:
            target = _plan_meal(actor, row, meal_id)
            if target.pk != item.meal_id:
                # The meal is the access parent: a new row in the other meal, the old one deleted logically.
                from .models import MealItemSubstitute
                from .plans import copy_item

                substitutes = list(MealItemSubstitute.objects.filter(plan=row, item=item))
                copy_item(item, target, row, position=next_position(MealItem, meal=target), substitutes=substitutes)
                for sub in substitutes:
                    sub.delete()
                item.delete()
        else:
            siblings = list(MealItem.objects.filter(meal_id=item.meal_id).order_by("position", "sysid"))
            index = next(number for number, sibling in enumerate(siblings) if sibling.pk == item.pk)
            other = index - 1 if direction == "up" else index + 1
            if 0 <= other < len(siblings):
                neighbor = siblings[other]
                first, second = item.position, neighbor.position
                if first == second:
                    second = first + (1 if direction == "down" else -1)
                common.apply_changes(item, {"position": second})
                common.apply_changes(neighbor, {"position": first})
        touch(row)
        return _plan_info(actor, row)

    @service_method(read_only=True, since="0.1.0")
    def totals(self, *, actor: Any, plan_id: UUID) -> PlanTotalsInfo:
        """Totals per meal and per day from the photographs, the percentage of the targets, the energy share of the
        macronutrients and the DRI of the photographed profile (RF-16).

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound.
        Efeitos: nenhum.
        """
        from .models import MealPlan

        row = policies.clinical_row(MealPlan, actor=actor, row_id=plan_id, field="plan_id")
        return _plan_totals(row)

    @service_method(read_only=True, since="0.1.0")
    def alerts(self, *, actor: Any, plan_id: UUID) -> tuple[PlanAlertInfo, ...]:
        """Allergies of the chart, and intolerances and restrictions of the nutrition profile, matched against the plan's foods (RF-23).

        A severe allergy, or one of unknown severity, is serious: finalizing needs the acknowledgement.
        Autorização: leitura do espaço **e** do prontuário (as alergias pelo serviço do Core).
        Erros: NotFound.
        Efeitos: a leitura das alergias vai para a trilha do prontuário (pelo Core).
        """
        from .models import MealPlan

        row = policies.clinical_row(MealPlan, actor=actor, row_id=plan_id, field="plan_id")
        return _plan_alerts(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def finalize(
        self, *, actor: Any, plan_id: UUID, acknowledge_alerts: bool = False, expected_revision: int
    ) -> PlanInfo:
        """Finalize and seal the actor's draft with its meals, items and substitutes.

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; Conflict("empty") sem refeição com alimento (ou texto, no plano livre);
        Conflict("alerts") com alerta grave sem ``acknowledge_alerts``; Conflict("final") ou
        Conflict("stale_revision").
        Efeitos: grava os alertas graves reconhecidos, sela o plano (filhos no selo), publica
        ``med_nutrition.plan_finalized`` (código, prontuário, paciente, situação) e atualiza o último registro.
        """
        from django.utils import timezone

        from skeleton.records.sealing import seal_record
        from skeleton.service_api.events import EventService

        from .models import Meal, MealItem, MealPlan
        from .plans import seal_payload

        if type(acknowledge_alerts) is not bool:
            raise InvalidInput({"acknowledge_alerts": [gettext("Informe sim ou não.")]})
        row = _own_plan(actor, plan_id, expected_revision)
        if row.kind == "free":
            empty = not Meal.objects.filter(plan=row).exclude(free_text="").exists()
        else:
            empty = not MealItem.objects.filter(plan=row).exists()
        if empty:
            raise Conflict("empty", gettext("Inclua ao menos uma refeição com alimentos antes de finalizar."))
        serious = sorted(alert.code for alert in _plan_alerts(actor, row) if alert.serious)
        if serious and not acknowledge_alerts:
            raise Conflict("alerts", gettext("Há alerta grave de alergia: confirme que está ciente para finalizar."))
        common.apply_changes(row, {"status": MealPlan.Status.FINAL, "acknowledged_alerts": serious})
        current = MealPlan.objects.get(pk=row.pk)
        sealed = seal_record(current, user=actor, expected_revision=current.revision, extra=seal_payload(current))
        EventService().publish(
            actor=actor,
            event_type="med_nutrition.plan_finalized",
            record_id=sealed.pk,
            data=(
                ("code", sealed.code),
                ("chart", str(sealed.chart_id)),
                ("patient", str(sealed.patient_id)),
                ("status", sealed.status),
            ),
        )
        _touch_profile(actor, sealed.chart_id, timezone.now())
        return _plan_info(actor, sealed)

    @service_method(read_only=False, since="0.1.0")
    def supersede(self, *, actor: Any, plan_id: UUID, idempotency_key: str) -> PlanInfo:
        """A new draft from a finalized plan, with its meals, items and substitutes copied (``supersedes``).

        Autorização: leitura do plano e alteração no espaço **e** no prontuário.
        Erros: NotFound; Forbidden; Conflict("draft") para plano ainda em rascunho.
        Efeitos: grava o rascunho novo; a mesma chave devolve o já criado.
        """
        from django.utils import timezone

        from skeleton.service_api.sequences import SequenceService

        from .models import MealPlan
        from .plans import copy_children
        from .registration import PLAN_SEQUENCE

        old = policies.clinical_row(MealPlan, actor=actor, row_id=plan_id, field="plan_id")
        if old.sealed_at is None:
            raise Conflict("draft", gettext("Altere o próprio rascunho; só um plano finalizado vira um plano novo."))
        key = common.key(idempotency_key)
        container, chart = policies.require_clinical_create(MealPlan, actor=actor, chart_id=old.chart_id)
        sysid = common.deterministic_id("plan", actor, key)
        existing = MealPlan.objects.filter(pk=sysid).first()
        if existing is not None:
            return _plan_info(actor, existing)
        row = MealPlan(
            sysid=sysid,
            organization_id=container.organization_id,
            workspace=container,
            chart_id=chart.sysid,
            archive_id=chart.archive_id,
            patient_id=chart.patient_id,
            code=SequenceService().next_number(actor=actor, key=PLAN_SEQUENCE).formatted,
            author_id=actor.pk,
            supersedes=old,
            **{
                name: getattr(old, name)
                for name in (
                    "title",
                    "kind",
                    "food_source_code",
                    "food_source_version",
                    "target_kcal",
                    "target_macros",
                    "starts_on",
                    "ends_on",
                    "internal_note",
                    "patient_guidance",
                    "sex",
                    "age_months",
                    "life_stage",
                )
            },
        )
        row.save()
        copy_children(old, row)
        _touch_profile(actor, chart.sysid, timezone.now())
        return _plan_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def archive(self, *, actor: Any, plan_id: UUID, expected_revision: int) -> PlanInfo:
        """Archive a finalized plan (it stays sealed and readable; the status is outside the seal).

        Autorização: alteração no espaço **e** no prontuário.
        Erros: NotFound; Forbidden; Conflict("draft") para rascunho; Conflict("stale_revision").
        Efeitos: grava a situação ``archived``.
        """
        from .models import MealPlan

        row = policies.clinical_row(MealPlan, actor=actor, row_id=plan_id, field="plan_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        if row.sealed_at is None:
            raise Conflict("draft", gettext("Só um plano finalizado é arquivado."))
        common.apply_changes(row, {"status": MealPlan.Status.ARCHIVED})
        return _plan_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def change_food_source(
        self, *, actor: Any, plan_id: UUID, food_source: str, confirm: bool = False, expected_revision: int
    ) -> SourceChangeReport:
        """Change the plan's food table (RN-05): the report says which items have an equivalent (same normalized name
        in the new table) and which do not; only with ``confirm`` anything is written.

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho; leitura da biblioteca.
        Erros: NotFound; Forbidden; InvalidInput em ``food_source`` (tabela não carregada ou a mesma) ou
        ``confirm``; Conflict("free"); Conflict("final") ou Conflict("stale_revision").
        Efeitos: sem ``confirm``, nenhum. Com ``confirm``, os itens com equivalente recebem a fotografia nova e a
        mesma quantidade em gramas, os sem equivalente ficam marcados, e a tabela do plano muda.
        """
        from applications.med_foods.service_api import FoodService

        from .calc.meals import fold
        from .models import MealItem
        from .plans import touch

        if type(confirm) is not bool:
            raise InvalidInput({"confirm": [gettext("Informe sim ou não.")]})
        row = _own_plan(actor, plan_id, expected_revision)
        if row.kind == "free":
            raise Conflict("free", gettext("O plano livre não tem tabela de alimentos."))
        code, version = _current_source(actor, food_source)
        if not code or (code, version) == (row.food_source_code, row.food_source_version):
            raise InvalidInput({"food_source": [gettext("Escolha outra tabela carregada.")]})
        foods = FoodService()
        matched: list[tuple[Any, Any]] = []
        unmatched: list[Any] = []
        unchanged = 0
        items = list(MealItem.objects.filter(plan=row).order_by("position", "sysid"))
        for item in items:
            if item.source_code == "custom" or (item.source_code, item.source_version) == (code, version):
                unchanged += 1
                continue
            name = fold(item.food_name)
            hit = next(
                (
                    hit
                    for hit in foods.search(
                        actor=actor, query=item.food_name[:100], sources=(code,), include_own=False, limit=10
                    )
                    if fold(hit.name) == name
                ),
                None,
            )
            if hit is None:
                unmatched.append(item)
            else:
                matched.append((item, hit))
        energies = {item.pk: _energy(item) for item in items}
        before = _day_energy(energies)
        for item, hit in matched:
            energies[item.pk] = hit.energy_kcal * item.grams / 100 if hit.energy_kcal is not None else None
        after = _day_energy(energies)
        if confirm:
            vectors = {
                vector.ref: vector
                for vector in (
                    foods.food_vectors(actor=actor, refs=tuple(hit.ref for _item, hit in matched)) if matched else ()
                )
            }
            for item, hit in matched:
                vector = vectors[hit.ref]
                common.apply_changes(
                    item,
                    {
                        "food_ref": vector.ref,
                        "food_name": vector.name,
                        "source_code": vector.source_code,
                        "source_version": vector.source_version,
                        "group_code": vector.group_code,
                        "nutrients_per_100g": {key: str(value) for key, value in vector.nutrients},
                        "measure_key": "",
                        "measure_label": "",
                        "measure_grams": None,
                        "quantity": item.grams.quantize(Decimal("0.001")),
                        "source_mismatch": False,
                    },
                )
            for item in unmatched:
                common.apply_changes(item, {"source_mismatch": True})
            if not common.apply_changes(row, {"food_source_code": code, "food_source_version": version}):
                touch(row)
        return SourceChangeReport(
            code,
            version,
            tuple(SourceChangeItem(item.pk, item.food_name, hit.ref, hit.name) for item, hit in matched),
            tuple(SourceChangeItem(item.pk, item.food_name, "", "") for item in unmatched),
            unchanged,
            confirm,
            row.revision,
            before,
            after,
        )

    @service_method(read_only=True, since="0.1.0")
    def suggest_substitutes(
        self, *, actor: Any, plan_id: UUID, item_id: UUID, basis: str = "group", query: str = ""
    ) -> tuple[SubstituteOption, ...]:
        """The options of ``substitute_search``, without the count of what was left out.

        Autorização: leitura do espaço **e** do prontuário; leitura da biblioteca.
        Erros: NotFound; InvalidInput em ``basis`` ou ``query`` (``kcal`` pede ao menos 2 letras).
        Efeitos: a leitura das alergias vai para a trilha do prontuário (pelo Core).
        """
        return self.substitute_search(actor=actor, plan_id=plan_id, item_id=item_id, basis=basis, query=query).options

    @service_method(read_only=True, since="0.4.0")
    def substitute_search(
        self, *, actor: Any, plan_id: UUID, item_id: UUID, basis: str = "group", query: str = ""
    ) -> SubstituteSearch:
        """Foods with the same energy as an item, in a household measure (RF-18): by its food group (within ±10 %)
        or, with ``basis="kcal"``, among the foods of ``query``, with the difference in kcal.

        By group, a food with something the patient avoids (allergy, intolerance or restriction) is left out and
        counted; in a search by name it comes marked with ``alert``.
        Autorização: leitura do espaço **e** do prontuário; leitura da biblioteca.
        Erros: NotFound; InvalidInput em ``basis`` ou ``query`` (``kcal`` pede ao menos 2 letras).
        Efeitos: a leitura das alergias vai para a trilha do prontuário (pelo Core).
        """
        from applications.med_foods.service_api import FoodService

        from .calc.meals import causes_of
        from .calc.substitutions import Candidate, suggest
        from .models import MealItem, MealPlan

        if basis not in ("group", "kcal"):
            raise InvalidInput({"basis": [gettext("Use por grupo ou por calorias.")]})
        if basis == "kcal" and (not isinstance(query, str) or not 2 <= len(query.strip()) <= 100):
            raise InvalidInput({"query": [gettext("Busque um alimento com ao menos 2 letras.")]})
        row = policies.clinical_row(MealPlan, actor=actor, row_id=plan_id, field="plan_id")
        item = (
            policies.child_queryset(MealItem, actor=actor, action="read", field="plan", parents=[row.pk])
            .filter(pk=as_uuid(item_id, field="item_id"))
            .first()
        )
        if item is None:
            raise NotFound()
        nothing = SubstituteSearch((), 0)
        target = _energy(item)
        if not target:
            return nothing
        foods = FoodService()
        sources = (row.food_source_code,) if row.food_source_code else None
        if basis == "group":
            if not item.group_code:
                return nothing
            hits = foods.search(actor=actor, query="", sources=sources, group=item.group_code, limit=50)
        else:
            hits = foods.search(actor=actor, query=query.strip(), sources=sources, limit=30)
        causes = causes_of(**_alert_inputs(actor, row))
        avoided = {hit.ref for hit in hits if any(cause.matches(hit.name) for cause in causes)} - {item.food_ref}
        hidden = len(avoided) if basis == "group" else 0
        refs = tuple(
            hit.ref for hit in hits if hit.ref != item.food_ref and (basis != "group" or hit.ref not in avoided)
        )
        if not refs:
            return SubstituteSearch((), hidden)
        candidates = tuple(
            Candidate(
                vector.ref,
                vector.name,
                vector.group_code,
                vector.nutrient_map().get("energy_kcal"),
                tuple(
                    ("serving" if measure.sysid is None else str(measure.sysid), measure.label, measure.grams)
                    for measure in vector.measures
                ),
            )
            for vector in foods.food_vectors(actor=actor, refs=refs)
        )
        found = suggest(
            target_kcal=target,
            candidates=candidates,
            exclude_ref=item.food_ref,
            tolerance=Decimal("0.10") if basis == "group" else None,
        )
        return SubstituteSearch(
            tuple(
                SubstituteOption(
                    option.ref,
                    option.name,
                    option.measure_key,
                    option.measure_label,
                    option.measure_grams,
                    option.quantity,
                    option.grams,
                    option.kcal,
                    option.diff_kcal,
                    option.ref in avoided,
                )
                for option in found
            ),
            hidden,
        )

    @service_method(read_only=False, since="0.1.0")
    def add_substitute(
        self, *, actor: Any, plan_id: UUID, item_id: UUID, data: PlanItemInput, basis: str, expected_revision: int
    ) -> PlanInfo:
        """Record a substitute of an item, photographed like an item.

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho; leitura da biblioteca.
        Erros: NotFound; Forbidden; InvalidInput em ``basis``, ``food_ref`` (o próprio alimento, inexistente ou de
        outra tabela), ``quantity`` ou ``measure``; Conflict("full") acima de 6 por item; Conflict("final") ou
        Conflict("stale_revision").
        Efeitos: grava o substituto e move a revisão do plano.
        """
        from .models import MealItemSubstitute
        from .plans import touch

        if basis not in MealItemSubstitute.Basis.values:
            raise InvalidInput({"basis": [gettext("Use por grupo ou por calorias.")]})
        clean = _clean_plan_item(data)
        row = _own_plan(actor, plan_id, expected_revision)
        item = _plan_item(actor, row, item_id)
        if clean.food_ref == item.food_ref:
            raise InvalidInput({"food_ref": [gettext("O substituto é outro alimento.")]})
        if MealItemSubstitute.objects.filter(item=item).count() >= SUBSTITUTE_LIMIT:
            raise Conflict("full", gettext("O item chegou ao limite de 6 substitutos."))
        photo = _photograph(actor, row, clean)
        photo.pop("_group_code")
        MealItemSubstitute(organization_id=row.organization_id, item=item, plan=row, basis=basis, **photo).save()
        touch(row)
        return _plan_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def remove_substitute(self, *, actor: Any, plan_id: UUID, substitute_id: UUID, expected_revision: int) -> PlanInfo:
        """Remove a substitute (logical deletion).

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; Conflict("final") ou Conflict("stale_revision").
        Efeitos: exclusão lógica e revisão do plano movida.
        """
        from .models import MealItemSubstitute
        from .plans import touch

        row = _own_plan(actor, plan_id, expected_revision)
        sub = (
            policies.child_queryset(MealItemSubstitute, actor=actor, action="update", field="plan", parents=[row.pk])
            .filter(pk=as_uuid(substitute_id, field="substitute_id"))
            .first()
        )
        if sub is None:
            raise NotFound()
        sub.delete()
        touch(row)
        return _plan_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def issue_document(self, *, actor: Any, plan_id: UUID, confirm_allergies: bool = False) -> PlanInfo:
        """Issue the finalized plan as a document of the chart (kind ``med_nutrition.meal_plan``) with its canonical
        text: sealed by the records app and signable by another app without code here (RF-37).

        When a plan it replaces was already a document, the new one replaces that document.
        Autorização: leitura do plano, alteração no prontuário (pelo Core); só o autor do plano.
        Erros: NotFound; Forbidden; Conflict("draft") para plano não finalizado; os erros de emissão do Core
        (Conflict("professional_required") sem ficha com conselho; Conflict("allergy") quando o texto cita uma
        alergia ativa e não vem ``confirm_allergies``).
        Efeitos: cria e emite o documento pelo ``RecordsService`` e grava a referência no plano; um plano já
        emitido devolve o mesmo documento.
        """
        from .models import MealPlan

        if type(confirm_allergies) is not bool:
            raise InvalidInput({"confirm_allergies": [gettext("Informe sim ou não.")]})
        row = policies.clinical_row(MealPlan, actor=actor, row_id=plan_id, field="plan_id", write=True, lock=True)
        _issue_plan_document(actor, row, confirm_allergies=confirm_allergies)
        return _plan_info(actor, row)

    @service_method(read_only=False, since="0.4.0")
    def deliver(
        self,
        *,
        actor: Any,
        plan_id: UUID,
        channel: str,
        confirm_allergies: bool = False,
        expected_revision: int,
    ) -> PlanInfo:
        """Hand a finalized plan to the patient: ``portal`` or ``print``; the last time and way stay in the plan.

        ``portal`` issues the document of the chart (as ``issue_document``) and queues its PDF, which is what the
        patient reads there; ``print`` only records that the sheet was handed over.
        Autorização: alteração no espaço **e** no prontuário; pelo portal, só o autor do plano.
        Erros: NotFound; Forbidden; InvalidInput em ``channel`` ou ``confirm_allergies``; Conflict("draft");
        Conflict("archived"); Conflict("stale_revision"); os de ``issue_document``.
        Efeitos: grava quando e como; pelo portal, também o documento, o PDF e o aviso ao paciente que o app
        do portal faz da emissão. A folha impressa depois da entrega pelo portal não tira o plano do portal:
        fica registrada a entrega pelo portal.
        """
        from django.utils import timezone

        from applications.med_records.service_api import RecordsService

        from .models import MealPlan

        if channel not in MealPlan.Delivery.values:
            raise InvalidInput({"channel": [gettext("Escolha o portal ou o papel.")]})
        if type(confirm_allergies) is not bool:
            raise InvalidInput({"confirm_allergies": [gettext("Informe sim ou não.")]})
        row = policies.clinical_row(MealPlan, actor=actor, row_id=plan_id, field="plan_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        if row.sealed_at is None:
            raise Conflict("draft", gettext("Finalize o plano antes de entregar."))
        if row.status == MealPlan.Status.ARCHIVED:
            raise Conflict("archived", gettext("O plano está arquivado."))
        if channel == MealPlan.Delivery.PORTAL:
            document_id = _issue_plan_document(actor, row, confirm_allergies=confirm_allergies)
            records = RecordsService()
            if not records.document_pdfs(actor=actor, document_id=document_id):
                records.issue_document_pdf(actor=actor, document_id=document_id, idempotency_key=f"plan-{row.pk}")
            delivery = {"delivered_at": timezone.now(), "delivered_via": channel}
            common.apply_changes(row, {**delivery, "delivery_content": _portal_content(actor, row)})
        elif row.delivered_via != MealPlan.Delivery.PORTAL:
            common.apply_changes(row, {"delivered_at": timezone.now(), "delivered_via": channel})
        return _plan_info(actor, row)

    @service_method(read_only=True, since="0.4.0", allow_external=True)
    def portal_plans(self, *, actor: Any) -> tuple[PortalPlanSummary, ...]:
        """The plans in force the person reads in the patient portal, by the patient's name.

        Only a finalized plan in force delivered through the portal, of a patient linked to the person with the
        scope ``documents``; never of a patient with the processing restricted, or who took back the consent of
        the purpose ``med_nutrition.patient_app``.
        Autorização: só no portal, pelo vínculo do paciente (``PatientService.portal_patients``).
        Erros: Forbidden fora do portal; NotFound sem acesso externo ativo.
        Efeitos: nenhum.
        """
        from . import portal

        return tuple(_portal_summary(row, name) for row, name in portal.plans_in_force(actor))

    @service_method(read_only=True, since="0.4.0", allow_external=True)
    def portal_plan(self, *, actor: Any, plan_id: UUID) -> PortalPlanInfo:
        """A plan as the patient reads it: the meals, the household measures, the swaps and the guidance.

        Autorização: a de ``portal_plans``.
        Erros: Forbidden fora do portal; NotFound para todo plano que ``portal_plans`` não devolve (rascunho,
        arquivado, substituído, vencido, não entregue pelo portal, de outro paciente ou inexistente).
        Efeitos: nenhum.
        """
        from .plans import amount_text, items_of, meals_of, substitutes_of

        row, name = _portal_row(actor, plan_id)
        swaps: dict[UUID, list[tuple[str, str]]] = {}
        for swap in substitutes_of(row):
            amount = amount_text(swap.quantity, swap.measure_label, swap.grams)
            swaps.setdefault(swap.item_id, []).append((swap.food_name, amount))
        items: dict[UUID, list[PortalPlanItemInfo]] = {}
        for item in items_of(row):
            amount = amount_text(item.quantity, item.measure_label, item.grams)
            items.setdefault(item.meal_id, []).append(
                PortalPlanItemInfo(item.food_name, amount, item.note, tuple(swaps.get(item.pk, ())))
            )
        meals = tuple(
            PortalMealInfo(
                meal.label,
                meal.time.strftime("%H:%M") if meal.time else "",
                meal.free_text,
                tuple(items.get(meal.pk, ())),
            )
            for meal in meals_of(row)
        )
        return PortalPlanInfo(_portal_summary(row, name), meals, row.patient_guidance)

    @service_method(read_only=True, since="0.4.0", allow_external=True)
    def portal_shopping(self, *, actor: Any, plan_id: UUID, days: int = 7) -> PortalShoppingInfo:
        """The shopping list of a plan the person reads, for ``days`` days, with the recipes as they were when
        the plan was delivered. A plan written as free text has no list.

        Autorização: a de ``portal_plans``.
        Erros: Forbidden fora do portal; NotFound como em ``portal_plan`` e para plano sem alimentos;
        InvalidInput("days").
        Efeitos: nenhum.
        """
        from . import portal
        from .plans import items_of

        row, name = _portal_row(actor, plan_id)
        _shopping_days(days)
        items = items_of(row)
        if not items:
            raise NotFound()
        _author, recipes, groups = portal.read_content(row.delivery_content)
        found, _missing = _shopping_groups(items, days=days, recipes=recipes, groups=groups)
        return PortalShoppingInfo(_portal_summary(row, name), days, found)

    @service_method(read_only=False, since="0.4.0", allow_external=True)
    def portal_plan_pdf_url(self, *, actor: Any, plan_id: UUID) -> str:
        """The portal address of the PDF of a plan the person reads; "" while the PDF is not ready.

        Autorização: a de ``portal_plans`` e, para o documento, a de ``RecordsService.portal_document_url``.
        Erros: Forbidden fora do portal; NotFound como em ``portal_plan``.
        Efeitos: o prontuário registra na trilha a impressão pela pessoa do portal.
        """
        from applications.med_records.service_api import RecordsService

        row, _name = _portal_row(actor, plan_id)
        records = RecordsService()
        for document in records.portal_documents(actor=actor):
            if document.sysid == row.document_id and document.pdf_id is not None:
                return records.portal_document_url(actor=actor, document_id=document.sysid, pdf_id=document.pdf_id)
        return ""


def _portal_row(actor: Any, plan_id: UUID) -> tuple[Any, str]:
    from . import portal

    wanted = as_uuid(plan_id, field="plan_id")
    found = next(((row, name) for row, name in portal.plans_in_force(actor) if row.pk == wanted), None)
    if found is None:
        raise NotFound()
    return found


def _portal_summary(row: Any, patient_name: str) -> PortalPlanSummary:
    from . import portal
    from .models import MealPlan

    author, _recipes, _groups = portal.read_content(row.delivery_content)
    return PortalPlanSummary(row.pk, patient_name, author, row.ends_on, row.kind == MealPlan.Kind.CALCULATED)


def _portal_content(actor: Any, row: Any) -> dict[str, Any]:
    """What the portal's person cannot ask the food library and the agenda, asked now by who delivers the plan."""
    from . import portal
    from .plans import items_of

    items = items_of(row)
    recipes: dict[str, Any] = {}
    groups: dict[str, str] = {}
    if items:
        try:
            recipes, groups, _changed = _shopping_sources(actor, items)
        except (NotFound, Forbidden):  # The library is closed to this person: the list keeps one line by food.
            pass
    used = {item.group_code for item in items}
    used |= {part.group_code for recipe in recipes.values() for part in recipe.ingredients}
    return portal.write_content(
        author=common.author_line(actor, row.author_id),
        recipes=recipes,
        groups={code: name for code, name in groups.items() if code in used},
    )


def _issue_plan_document(actor: Any, row: Any, *, confirm_allergies: bool) -> UUID:
    """The document of the author's finalized plan, issued now when the plan has none; ``row`` is locked."""
    from applications.med_records.service_api import RecordsService

    from .plans import document_to_replace, meal_plan_text
    from .registration import MEAL_PLAN_DOCUMENT

    if row.sealed_at is None:
        raise Conflict("draft", gettext("Finalize o plano antes de emitir o documento."))
    if row.author_id != actor.pk:
        raise Forbidden(gettext("Só quem fez o plano emite o documento."))
    if row.document_id is not None:
        return row.document_id
    records = RecordsService()
    title = gettext("Plano alimentar %(code)s") % {"code": row.code}
    body, key = meal_plan_text(row), f"plan-{row.pk}"
    draft = None
    replaced = document_to_replace(row)
    if replaced is not None:
        try:
            draft = records.replace_document(actor=actor, document_id=replaced, idempotency_key=key)
        except (Forbidden, NotFound):  # another professional's document stays as it is
            draft = None
        else:
            draft = records.update_document(
                actor=actor,
                document_id=draft.header.sysid,
                title=title,
                body=body,
                expected_revision=draft.header.revision,
            )
    if draft is None:
        draft = records.draft_document(
            actor=actor, chart_id=row.chart_id, kind=MEAL_PLAN_DOCUMENT, title=title, body=body, idempotency_key=key
        )
    if not draft.header.issued:
        cited = records.document_allergy_alerts(actor=actor, document_id=draft.header.sysid)
        if cited and not confirm_allergies:
            raise Conflict("allergy", gettext("O plano cita uma alergia do paciente: confirme antes de emitir."))
        draft = records.issue_document(
            actor=actor,
            document_id=draft.header.sysid,
            expected_revision=draft.header.revision,
            confirmed_allergy_ids=tuple(item.sysid for item in cited),
        )
    common.apply_changes(row, {"document_id": draft.header.sysid})
    return draft.header.sysid


def _clean_meal(label: object, time: object, free_text: object) -> dict[str, Any]:
    from datetime import time as clock

    errors: dict[str, list[str]] = {}
    if not isinstance(label, str) or not 1 <= len(label.strip()) <= 60:
        errors["label"] = [gettext("Dê um nome à refeição (até 60 caracteres).")]
    when = None
    if not isinstance(time, str):
        errors["time"] = [gettext("Use um horário.")]
    elif time:
        try:
            when = clock.fromisoformat(time)
        except ValueError:
            errors["time"] = [gettext("Use um horário.")]
    if not isinstance(free_text, str) or len(free_text) > TEXT_LIMIT:
        errors["free_text"] = [gettext("Use até 2000 caracteres.")]
    if errors:
        raise InvalidInput(errors)
    return {"label": label.strip(), "time": when, "free_text": free_text.strip()}


def _day_energy(energies: dict[Any, Decimal | None]) -> Decimal | None:
    known = [value for value in energies.values() if value is not None]
    return sum(known, Decimal(0)) if known else None


def _plan_totals(row: Any) -> PlanTotalsInfo:
    from applications.med_foods.service_api import round_output

    from .calc import dri
    from .calc.meals import plan_totals
    from .plans import snapshot, targets

    found = plan_totals(snapshot(row), targets(row))
    comparisons = dri.compare(
        dict(found.day), sex=row.sex, age_months=row.age_months, stage=row.life_stage, incomplete=found.incomplete
    )
    return PlanTotalsInfo(
        tuple(
            MealTotalsInfo(UUID(meal.key), meal.label, meal.values, tuple(sorted(meal.incomplete)))
            for meal in found.meals
        ),
        found.day,
        tuple(sorted(found.incomplete)),
        found.target_percent,
        found.energy_share,
        tuple(
            DriComparisonInfo(
                item.nutrient,
                round_output(item.nutrient, item.intake) if item.intake is not None else None,
                item.reference.ear if item.reference else None,
                item.reference.rda if item.reference else None,
                item.reference.ai if item.reference else None,
                item.reference.ul if item.reference else None,
                item.reference.cdrr if item.reference else None,
                item.status,
                item.percent,
                item.reference.source if item.reference else "",
                dri.CHECKED,
            )
            for item in comparisons
        ),
    )


def _readable_templates(actor: Any, action: str = "read") -> Any:
    """The clinic's templates and the actor's own personal ones (another person's personal templates never)."""
    from django.db.models import Q

    from .models import PlanTemplate

    rows = policies.workspace_queryset(PlanTemplate, actor=actor, action=action)
    return rows.filter(Q(author__isnull=True) | Q(author_id=actor.pk))


REFS_PER_READ = 200


def _template_vectors(actor: Any, refs: tuple[str, ...]) -> dict[str, Any]:
    """The foods of one or many templates that still open, a fixed number of queries for each 200 of them."""
    from applications.med_foods.service_api import FoodService

    foods = FoodService()
    found = {}
    for start in range(0, len(refs), REFS_PER_READ):
        try:
            read = foods.food_vectors(actor=actor, refs=refs[start : start + REFS_PER_READ], skip_missing=True)
        except (NotFound, InvalidInput):  # no readable library, or a reference no version of the app wrote
            continue
        found.update({vector.ref: vector for vector in read})
    return found


def _apply_template(actor: Any, row: Any, template: Any) -> None:
    """Meals and items of a template into a new draft, the foods photographed again (missing ones left out)."""
    from datetime import time as clock

    from .models import Meal, MealItem

    meals = template.content.get("meals", []) if isinstance(template.content, dict) else []
    refs = tuple(
        dict.fromkeys(
            item["food_ref"]
            for meal in meals
            for item in meal.get("items", [])
            if isinstance(item, dict) and isinstance(item.get("food_ref"), str)
        )
    )
    vectors = _template_vectors(actor, refs)
    for position, meal in enumerate(meals[:PLAN_MEAL_LIMIT], start=1):
        time = None
        if meal.get("time"):
            try:
                time = clock.fromisoformat(meal["time"])
            except ValueError:
                time = None
        new_meal = Meal(
            organization_id=row.organization_id,
            plan=row,
            label=str(meal.get("label", ""))[:60] or gettext("Refeição"),
            time=time,
            position=position,
            free_text=str(meal.get("free_text", ""))[:TEXT_LIMIT] if row.kind == "free" else "",
        )
        new_meal.save()
        if row.kind == "free":
            continue
        for item_position, item in enumerate(meal.get("items", [])[:PLAN_ITEM_LIMIT], start=1):
            vector = vectors.get(item.get("food_ref"))
            if vector is None:
                continue
            try:
                data = _clean_plan_item(
                    PlanItemInput(vector.ref, Decimal(str(item.get("quantity", "0"))), str(item.get("measure_key", "")))
                )
                measure = _measure(vector, data.measure)
            except InvalidInput:
                continue
            from .calc.intake import item_grams

            MealItem(
                organization_id=row.organization_id,
                meal=new_meal,
                plan=row,
                position=item_position,
                food_ref=vector.ref,
                food_name=vector.name,
                source_code=vector.source_code,
                source_version=vector.source_version,
                group_code=vector.group_code,
                nutrients_per_100g={code: str(value) for code, value in vector.nutrients},
                measure_key=data.measure,
                measure_label=measure.label if measure else "",
                measure_grams=measure.grams if measure else None,
                quantity=data.quantity,
                grams=item_grams(data.quantity, measure.grams if measure else None),
                note=str(item.get("note", ""))[:200],
            ).save()


@dataclass(frozen=True, slots=True)
class TemplateInfo:
    sysid: UUID
    name: str
    tags: tuple[str, ...]
    personal: bool
    kind: str
    food_source_code: str
    food_source_version: str
    meal_count: int
    item_count: int
    is_active: bool
    revision: int


@dataclass(frozen=True, slots=True)
class TemplateFoodInfo:
    """A food of a template: ``name`` is empty when it no longer opens in the library."""

    ref: str
    name: str
    amount: str
    energy_kcal: Decimal | None


@dataclass(frozen=True, slots=True)
class TemplateMealInfo:
    label: str
    time: str
    free_text: str
    foods: tuple[TemplateFoodInfo, ...]


@dataclass(frozen=True, slots=True)
class TemplateDetail:
    """A template opened: its meals, the energy of the foods that still open and how many no longer do."""

    info: TemplateInfo
    meals: tuple[TemplateMealInfo, ...]
    energy_kcal: Decimal | None
    missing: int


def _template_refs(row: Any) -> list[str]:
    meals = row.content.get("meals", []) if isinstance(row.content, dict) else []
    return [
        item["food_ref"]
        for meal in meals
        for item in meal.get("items", [])
        if isinstance(item, dict) and isinstance(item.get("food_ref"), str)
    ]


def _template_details(actor: Any, rows: list[Any]) -> tuple[TemplateDetail, ...]:
    from .calc.intake import item_grams
    from .plans import amount_text

    refs = tuple(dict.fromkeys(ref for row in rows for ref in _template_refs(row)))
    vectors = _template_vectors(actor, refs)
    details = []
    for row in rows:
        meals = []
        energies: dict[Any, Decimal | None] = {}
        missing = 0
        for meal in row.content.get("meals", []) if isinstance(row.content, dict) else []:
            foods = []
            for item in meal.get("items", []):
                vector = vectors.get(item.get("food_ref"))
                try:
                    quantity = Decimal(str(item.get("quantity", "0")))
                    measure = _measure(vector, str(item.get("measure_key", ""))) if vector is not None else None
                except (InvalidInput, ArithmeticError):
                    vector = None
                if vector is None:
                    missing += 1
                    foods.append(TemplateFoodInfo(str(item.get("food_ref", "")), "", "", None))
                    continue
                grams = item_grams(quantity, measure.grams if measure else None)
                energy = dict(vector.nutrients).get("energy_kcal")
                energies[len(energies)] = energy * grams / 100 if energy is not None else None
                amount = amount_text(quantity, measure.label if measure else "", grams)
                foods.append(TemplateFoodInfo(vector.ref, vector.name, amount, energies[len(energies) - 1]))
            meals.append(
                TemplateMealInfo(
                    str(meal.get("label", "")), str(meal.get("time", "")), str(meal.get("free_text", "")), tuple(foods)
                )
            )
        details.append(TemplateDetail(_template_info(row), tuple(meals), _day_energy(energies), missing))
    return tuple(details)


def _template_info(row: Any) -> TemplateInfo:
    meals = row.content.get("meals", []) if isinstance(row.content, dict) else []
    return TemplateInfo(
        row.pk,
        row.name,
        tuple(row.tags),
        row.author_id is not None,
        row.kind,
        row.food_source_code,
        row.food_source_version,
        len(meals),
        sum(len(meal.get("items", [])) for meal in meals),
        row.is_active,
        row.revision,
    )


def _clean_template_text(name: object, tags: object) -> tuple[str, list[str]]:
    errors: dict[str, list[str]] = {}
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
        errors["name"] = [gettext("Dê um nome ao modelo (até 120 caracteres).")]
    if not isinstance(tags, tuple) or len(tags) > 10 or any(not isinstance(tag, str) or len(tag) > 40 for tag in tags):
        errors["tags"] = [gettext("Use até 10 etiquetas de até 40 caracteres.")]
    if errors:
        raise InvalidInput(errors)
    return name.strip(), sorted({tag.strip() for tag in tags if tag.strip()})


class TemplateService(ServiceAPI):
    """Meal plan templates (RF-20): the clinic's, or personal to their author; never patient data."""

    app_label = APP_LABEL

    @service_method(read_only=True, since="0.1.0")
    def templates(self, *, actor: Any, include_inactive: bool = False) -> tuple[TemplateInfo, ...]:
        """The clinic's templates and the actor's own personal ones, by name.

        Autorização: leitura do espaço.
        Erros: nenhum (sem leitura, a lista vem vazia).
        Efeitos: nenhum.
        """
        rows = _readable_templates(actor)
        if not include_inactive:
            rows = rows.filter(is_active=True)
        return tuple(_template_info(row) for row in rows.order_by("name", "sysid")[:200])

    @service_method(read_only=True, since="0.4.0")
    def details(self, *, actor: Any, include_inactive: bool = False) -> tuple[TemplateDetail, ...]:
        """The templates of ``templates`` with their meals, foods and energy, for the list of the clinic.

        The queries do not grow with the number of templates.
        Autorização: leitura do espaço; os alimentos pela biblioteca (sem ela, nenhum abre).
        Erros: nenhum (sem leitura, a lista vem vazia).
        Efeitos: nenhum.
        """
        rows = _readable_templates(actor)
        if not include_inactive:
            rows = rows.filter(is_active=True)
        return _template_details(actor, list(rows.order_by("name", "sysid")[:200]))

    @service_method(read_only=True, since="0.4.0")
    def template(self, *, actor: Any, template_id: UUID) -> TemplateDetail:
        """One template with its meals and foods.

        Autorização: leitura do espaço; o modelo pessoal, só o autor.
        Erros: NotFound.
        Efeitos: nenhum.
        """
        row = _readable_templates(actor).filter(pk=as_uuid(template_id, field="template_id")).first()
        if row is None:
            raise NotFound()
        return _template_details(actor, [row])[0]

    @service_method(read_only=False, since="0.1.0")
    def create_from_plan(
        self,
        *,
        actor: Any,
        plan_id: UUID,
        name: str,
        tags: tuple[str, ...] = (),
        personal: bool = False,
        idempotency_key: str,
    ) -> TemplateInfo:
        """A template from a plan: meal labels, times, free texts and, per item, food, measure, quantity and note.

        Nothing of the patient goes into the template (not the title, the targets, the notes or the guidance).
        Autorização: leitura do plano (espaço **e** prontuário) e criação de modelo no espaço.
        Erros: NotFound; Forbidden; InvalidInput em ``name``, ``tags`` ou ``personal``.
        Efeitos: grava o modelo; a mesma chave devolve o já criado.
        """
        from .models import Meal, MealItem, MealPlan, PlanTemplate

        clean_name, clean_tags = _clean_template_text(name, tags)
        if type(personal) is not bool:
            raise InvalidInput({"personal": [gettext("Informe sim ou não.")]})
        key = common.key(idempotency_key)
        plan = policies.clinical_row(MealPlan, actor=actor, row_id=plan_id, field="plan_id")
        container = policies.require_workspace_create(PlanTemplate, actor=actor)
        sysid = common.deterministic_id("template", actor, key)
        existing = PlanTemplate.objects.filter(pk=sysid).first()
        if existing is not None:
            return _template_info(existing)
        meals = list(
            policies.child_queryset(Meal, actor=actor, action="read", field="plan", parents=[plan.pk]).order_by(
                "position", "sysid"
            )
        )
        items = list(
            policies.child_queryset(MealItem, actor=actor, action="read", field="plan", parents=[plan.pk]).order_by(
                "position", "sysid"
            )
        )
        content = {
            "meals": [
                {
                    "label": meal.label,
                    "time": meal.time.isoformat(timespec="minutes") if meal.time else "",
                    "free_text": meal.free_text,
                    "items": [
                        {
                            "food_ref": item.food_ref,
                            "measure_key": item.measure_key,
                            "quantity": str(item.quantity),
                            "note": item.note,
                        }
                        for item in items
                        if item.meal_id == meal.pk
                    ],
                }
                for meal in meals
            ]
        }
        row = PlanTemplate(
            sysid=sysid,
            organization_id=container.organization_id,
            workspace=container,
            name=clean_name,
            tags=clean_tags,
            author_id=actor.pk if personal else None,
            kind=plan.kind,
            content=content,
            food_source_code=plan.food_source_code,
            food_source_version=plan.food_source_version,
        )
        row.save()
        return _template_info(row)

    @service_method(read_only=False, since="0.1.0")
    def update(
        self,
        *,
        actor: Any,
        template_id: UUID,
        name: str,
        tags: tuple[str, ...] = (),
        is_active: bool = True,
        expected_revision: int,
    ) -> TemplateInfo:
        """Rename, retag, deactivate or reactivate a template (a personal one only by its author).

        Autorização: alteração no modelo (derivada do espaço); o pessoal, só o autor.
        Erros: NotFound; Forbidden se só lê; InvalidInput em ``name``, ``tags`` ou ``is_active``;
        Conflict("stale_revision").
        Efeitos: grava os campos que mudaram.
        """
        clean_name, clean_tags = _clean_template_text(name, tags)
        if type(is_active) is not bool:
            raise InvalidInput({"is_active": [gettext("Informe sim ou não.")]})
        pk = as_uuid(template_id, field="template_id")
        if not _readable_templates(actor).filter(pk=pk).exists():
            raise NotFound()
        row = _readable_templates(actor, "update").select_for_update().filter(pk=pk).first()
        if row is None:
            raise Forbidden()
        common.check_revision(row, expected_revision)
        common.apply_changes(row, {"name": clean_name, "tags": clean_tags, "is_active": is_active})
        return _template_info(row)


def plan_of_document(*, actor: Any, document_id: UUID) -> PlanHeader | None:
    """The plan a document of the chart was issued from, when the actor reads it (the panel of the document)."""
    from .models import MealPlan

    row = policies.clinical_queryset(MealPlan, actor=actor, action="read").filter(document_id=document_id).first()
    return _plan_header(row) if row is not None else None


# ============================================================================ supplements and prescriptions (#40, #41)

PRODUCT_KINDS = ("commercial", "compounded")
RX_ITEM_LIMIT = 30


@dataclass(frozen=True, slots=True)
class ProductInput:
    """A product or compounded formula: ``ingredients`` are ``(code, amount per unit, unit)`` of the catalog."""

    name: str
    kind: str
    category: str
    ingredients: tuple[tuple[str, Decimal, str], ...]
    unit_label: str = "dose"
    default_route: str = "oral"


@dataclass(frozen=True, slots=True)
class ProductInfo:
    sysid: UUID
    name: str
    kind: str
    category: str
    ingredients: tuple[tuple[str, Decimal, str], ...]
    unit_label: str
    default_route: str
    is_active: bool
    allowed: bool
    revision: int


@dataclass(frozen=True, slots=True)
class IngredientInfo:
    code: str
    name: str
    category: str
    unit: str
    allowed: bool


def _categories(actor: Any) -> set[str]:
    from .council import custom_categories

    codes = set(
        ScopeCatalogItem.objects.filter(kind="supplement_category", is_current=True).values_list("code", flat=True)
    )
    return codes | {code for code, _label in custom_categories(actor=actor)} | {"injectable"}


def _clean_product(data: object, *, actor: Any) -> dict[str, Any]:
    from .calc.supplements import IngredientError, check_ingredients
    from .council import ingredient_catalog

    if not isinstance(data, ProductInput):
        raise InvalidInput({"data": [gettext("Use ProductInput.")]})
    errors: dict[str, list[str]] = {}
    if not isinstance(data.name, str) or not 1 <= len(data.name.strip()) <= 160:
        errors["name"] = [gettext("Dê um nome (até 160 caracteres).")]
    if data.kind not in PRODUCT_KINDS:
        errors["kind"] = [gettext("Escolha produto industrializado ou fórmula manipulada.")]
    if not isinstance(data.category, str) or data.category not in _categories(actor):
        errors["category"] = [gettext("Escolha a categoria.")]
    for name, value in (("unit_label", data.unit_label), ("default_route", data.default_route)):
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= 40:
            errors[name] = [gettext("Use de 1 a 40 caracteres.")]
    clean: tuple[tuple[str, Decimal, str], ...] = ()
    try:
        clean = check_ingredients(
            data.ingredients if isinstance(data.ingredients, tuple) else (), ingredient_catalog(actor=actor)
        )
    except IngredientError as error:
        errors[f"ingredients.{error.code}" if error.code else "ingredients"] = [_ingredient_message(error.reason)]
    if errors:
        raise InvalidInput(errors)
    return {
        "name": data.name.strip(),
        "kind": data.kind,
        "category": data.category,
        "ingredients": [{"code": code, "amount": str(amount), "unit": unit} for code, amount, unit in clean],
        "unit_label": data.unit_label.strip(),
        "default_route": data.default_route.strip(),
    }


def _ingredient_message(reason: str) -> str:
    return {
        "unknown": gettext("Ingrediente fora do catálogo."),
        "repeated": gettext("Ingrediente repetido."),
        "unit": gettext("Use a unidade do ingrediente no catálogo."),
        "amount": gettext("Use uma quantidade maior que zero."),
        "empty": gettext("Informe ao menos um ingrediente."),
    }.get(reason, gettext("Ingrediente inválido."))


def _formula_tuple(stored: list[dict[str, str]]) -> tuple[tuple[str, Decimal, str], ...]:
    return tuple((entry["code"], Decimal(entry["amount"]), entry["unit"]) for entry in stored)


def _product_info(row: Any, scope: CouncilScope) -> ProductInfo:
    from .council import item_allowed

    formula = _formula_tuple(row.ingredients)
    return ProductInfo(
        row.pk,
        row.name,
        row.kind,
        row.category,
        formula,
        row.unit_label,
        row.default_route,
        row.is_active,
        item_allowed(scope, category=row.category, kind=row.kind, ingredients=tuple(code for code, _a, _u in formula)),
        row.revision,
    )


class ProductService(ServiceAPI):
    """The clinic's catalog of supplement products and compounded formulas (RF-25)."""

    app_label = APP_LABEL

    @service_method(read_only=True, since="0.1.0")
    def ingredients(self, *, actor: Any) -> tuple[IngredientInfo, ...]:
        """The ingredients of the package catalog, with whether the actor may prescribe each one.

        Autorização: leitura do espaço.
        Erros: NotFound sem espaço legível.
        Efeitos: nenhum.
        """
        policies.require_workspace(actor)
        scope = council_scope(actor=actor)
        return tuple(
            IngredientInfo(
                item.code,
                item.name,
                item.category,
                item.unit,
                scope.active and (scope.allows("ingredient", item.code) or scope.allows("phytotherapic", item.code)),
            )
            for item in ingredient_catalog(actor=actor).values()
        )

    @service_method(read_only=True, since="0.1.0")
    def products(self, *, actor: Any, include_inactive: bool = False) -> tuple[ProductInfo, ...]:
        """The products of the clinic by name, each with whether the actor may prescribe it (category, type, ingredients).

        Autorização: leitura do espaço.
        Erros: nenhum (sem leitura, a lista vem vazia).
        Efeitos: nenhum.
        """
        from .models import SupplementProduct

        rows = policies.workspace_queryset(SupplementProduct, actor=actor, action="read")
        if not include_inactive:
            rows = rows.filter(is_active=True)
        scope = council_scope(actor=actor)
        return tuple(_product_info(row, scope) for row in rows.order_by("name", "sysid")[:500])

    @service_method(read_only=False, since="0.1.0")
    def create(self, *, actor: Any, data: ProductInput, idempotency_key: str) -> ProductInfo:
        """Add a product or formula to the clinic's catalog.

        Autorização: criação no espaço.
        Erros: NotFound; Forbidden; InvalidInput em ``name``, ``kind``, ``category`` (obrigatória, do catálogo),
        ``ingredients.<código>`` (fora do catálogo, repetido, unidade errada, quantidade inválida),
        ``unit_label`` ou ``default_route``.
        Efeitos: grava o produto; a mesma chave devolve o já criado.
        """
        from .models import SupplementProduct

        values = _clean_product(data, actor=actor)
        key = common.key(idempotency_key)
        container = policies.require_workspace_create(SupplementProduct, actor=actor)
        sysid = common.deterministic_id("product", actor, key)
        row = SupplementProduct.objects.filter(pk=sysid).first()
        if row is None:
            row = SupplementProduct(
                sysid=sysid, organization_id=container.organization_id, workspace=container, **values
            )
            row.save()
        return _product_info(row, council_scope(actor=actor))

    @service_method(read_only=False, since="0.1.0")
    def update(
        self, *, actor: Any, product_id: UUID, data: ProductInput, is_active: bool = True, expected_revision: int
    ) -> ProductInfo:
        """Change a product (items already prescribed keep their photograph), or deactivate it.

        Autorização: alteração no produto (derivada do espaço).
        Erros: NotFound; Forbidden se só lê; InvalidInput como em ``create`` e em ``is_active``;
        Conflict("stale_revision").
        Efeitos: grava os campos que mudaram.
        """
        from .models import SupplementProduct

        values = _clean_product(data, actor=actor)
        if type(is_active) is not bool:
            raise InvalidInput({"is_active": [gettext("Informe sim ou não.")]})
        pk = as_uuid(product_id, field="product_id")
        if not policies.workspace_queryset(SupplementProduct, actor=actor, action="read").filter(pk=pk).exists():
            raise NotFound()
        row = (
            policies.workspace_queryset(SupplementProduct, actor=actor, action="update")
            .select_for_update()
            .filter(pk=pk)
            .first()
        )
        if row is None:
            raise Forbidden()
        common.check_revision(row, expected_revision)
        common.apply_changes(row, {**values, "is_active": is_active})
        return _product_info(row, council_scope(actor=actor))


@dataclass(frozen=True, slots=True)
class PrescriptionItemInput:
    """A product of the catalog (``product_id``) or a compounded formula (``formula`` with ``category`` and
    ``display_name``), with the posology: ``quantity`` units per take, ``times_per_day``, ``duration_days``."""

    product_id: UUID | None = None
    category: str = ""
    display_name: str = ""
    formula: tuple[tuple[str, Decimal, str], ...] = ()
    quantity: Decimal = Decimal(1)
    unit_label: str = ""
    times_per_day: int = 1
    duration_days: int | None = None
    route: str = ""
    instructions: str = ""


@dataclass(frozen=True, slots=True)
class PrescriptionItemInfo:
    sysid: UUID
    position: int
    category: str
    kind: str
    product_ref: str
    display_name: str
    formula: tuple[tuple[str, Decimal, str], ...]
    quantity: Decimal
    unit_label: str
    times_per_day: int
    duration_days: int | None
    route: str
    instructions: str
    # Whether the actor may prescribe it now; an item left out of the selection stays marked in a draft.
    allowed: bool


@dataclass(frozen=True, slots=True)
class DoseAlertInfo:
    """A daily amount above the UL of the age (``kind="ul"``) or out of the organization's daily range
    (``above_range``/``below_range``, #89; ``ul`` then holds the bound that was crossed)."""

    item_id: UUID
    ingredient: str
    name: str
    daily: Decimal
    ul: Decimal
    unit: str
    kind: str = "ul"


@dataclass(frozen=True, slots=True)
class PrescriptionHeader:
    sysid: UUID
    code: str
    chart_id: UUID
    patient_id: UUID
    status: str
    author_id: UUID
    created_at: datetime
    issued_at: datetime | None
    revision: int
    item_names: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PrescriptionInfo:
    header: PrescriptionHeader
    encounter_id: UUID | None
    protocol_id: UUID | None
    supersedes_id: UUID | None
    patient_guidance: str
    age_months: int
    council_label: str
    scope_token: str
    items: tuple[PrescriptionItemInfo, ...]
    alerts: tuple[DoseAlertInfo, ...]
    acknowledged_alerts: tuple[str, ...]
    sealed: bool
    seal_digest: str
    writable: bool
    document_id: UUID | None
    skipped: int = 0
    training_phase_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class PrescriptionTemplateInfo:
    sysid: UUID
    name: str
    protocol: str
    personal: bool
    item_count: int
    is_active: bool
    revision: int


def _rx_header(row: Any, item_names: tuple[str, ...] = ()) -> PrescriptionHeader:
    return PrescriptionHeader(
        row.pk,
        row.code,
        row.chart_id,
        row.patient_id,
        row.status,
        row.author_id,
        row.created_at,
        row.issued_at,
        row.revision,
        item_names,
    )


def _rx_info(actor: Any, row: Any, *, skipped: int = 0) -> PrescriptionInfo:
    from .council import item_allowed
    from .prescriptions import alerts, formula, items_of

    items = items_of(row)  # ``row`` is authorized by the conjunction; the items derive from it
    scope = council_scope(actor=actor)
    return PrescriptionInfo(
        _rx_header(row),
        row.encounter_id,
        row.protocol_id,
        row.supersedes_id,
        row.patient_guidance,
        row.age_months,
        row.council_label,
        row.scope_token,
        tuple(
            PrescriptionItemInfo(
                item.pk,
                item.position,
                item.category,
                item.kind,
                item.product_ref,
                item.display_name,
                formula(item),
                item.quantity,
                item.unit_label,
                item.times_per_day,
                item.duration_days,
                item.route,
                item.instructions,
                item_allowed(
                    scope,
                    category=item.category,
                    kind=item.kind,
                    ingredients=tuple(code for code, _a, _u in formula(item)),
                ),
            )
            for item in items
        ),
        tuple(
            DoseAlertInfo(UUID(alert.key), alert.ingredient, alert.name, alert.daily, alert.ul, alert.unit, alert.kind)
            for alert in alerts(row, items, catalog=ingredient_catalog(actor=actor))
        ),
        tuple(row.acknowledged_alerts),
        row.sealed_at is not None,
        row.seal_digest,
        row.sealed_at is None and row.author_id == actor.pk,
        row.document_id,
        skipped,
        row.training_phase_id,
    )


def _own_rx(actor: Any, prescription_id: object, expected_revision: object) -> Any:
    from .models import SupplementPrescription

    row = policies.clinical_row(
        SupplementPrescription, actor=actor, row_id=prescription_id, field="prescription_id", write=True, lock=True
    )
    if row.sealed_at is not None:
        raise Conflict("issued", gettext("A prescrição já foi emitida: corrija com uma nova a partir dela."))
    if row.author_id != actor.pk:
        raise Forbidden(gettext("Só quem iniciou a prescrição a altera."))
    common.check_revision(row, expected_revision)
    return row


def _rx_item_values(actor: Any, data: object, scope: CouncilScope) -> dict[str, Any]:
    """The values of an item, from a product (photographed) or a formula, refused out of the actor's scope."""
    from .calc.supplements import IngredientError, check_ingredients
    from .council import ingredient_catalog, item_allowed
    from .models import SupplementProduct

    if not isinstance(data, PrescriptionItemInput):
        raise InvalidInput({"data": [gettext("Use PrescriptionItemInput.")]})
    errors: dict[str, list[str]] = {}
    try:
        quantity = Decimal(str(data.quantity))
        if not quantity.is_finite() or not Decimal(0) < quantity <= Decimal(1000) or quantity.as_tuple().exponent < -3:
            raise ValueError
    except (ValueError, ArithmeticError):
        errors["quantity"] = [gettext("Use uma quantidade maior que zero.")]
        quantity = Decimal(1)
    if type(data.times_per_day) is not int or not 1 <= data.times_per_day <= 12:
        errors["times_per_day"] = [gettext("Use de 1 a 12 vezes ao dia.")]
    if data.duration_days is not None and (type(data.duration_days) is not int or not 1 <= data.duration_days <= 365):
        errors["duration_days"] = [gettext("Use de 1 a 365 dias.")]
    if not isinstance(data.instructions, str) or len(data.instructions) > 500:
        errors["instructions"] = [gettext("Use até 500 caracteres.")]
    for name in ("unit_label", "route"):
        value = getattr(data, name)
        if not isinstance(value, str) or len(value) > 40:
            errors[name] = [gettext("Use até 40 caracteres.")]
    if data.product_id is not None:
        product = (
            policies.workspace_queryset(SupplementProduct, actor=actor, action="read")
            .filter(pk=as_uuid(data.product_id, field="product_id"), is_active=True)
            .first()
        )
        if product is None:
            errors["product_id"] = [gettext("Produto não encontrado no catálogo da clínica.")]
            values: dict[str, Any] = {}
        else:
            values = {
                "category": product.category,
                "kind": product.kind,
                "product_ref": str(product.pk),
                "display_name": product.name,
                "formula": product.ingredients,
                "unit_label": data.unit_label.strip() or product.unit_label,
                "route": data.route.strip() or product.default_route,
            }
    else:
        values = {}
        if not isinstance(data.category, str) or data.category not in _categories(actor):
            errors["category"] = [gettext("Escolha a categoria.")]
        if not isinstance(data.display_name, str) or not 1 <= len(data.display_name.strip()) <= 160:
            errors["display_name"] = [gettext("Dê um nome à fórmula (até 160 caracteres).")]
        try:
            clean = check_ingredients(
                data.formula if isinstance(data.formula, tuple) else (), ingredient_catalog(actor=actor)
            )
        except IngredientError as error:
            errors[f"formula.{error.code}" if error.code else "formula"] = [_ingredient_message(error.reason)]
            clean = ()
        values = {
            "category": data.category,
            "kind": "compounded",
            "product_ref": "",
            "display_name": str(data.display_name).strip(),
            "formula": [{"code": code, "amount": str(amount), "unit": unit} for code, amount, unit in clean],
            "unit_label": str(data.unit_label).strip() or gettext("dose"),
            "route": str(data.route).strip() or "oral",
        }
    if errors:
        raise InvalidInput(errors)
    codes = tuple(entry["code"] for entry in values["formula"])
    if not item_allowed(scope, category=values["category"], kind=values["kind"], ingredients=codes):
        raise Forbidden(gettext("Este item está fora do que você pode prescrever."), code="council_scope")
    return {
        **values,
        "quantity": quantity,
        "times_per_day": data.times_per_day,
        "duration_days": data.duration_days,
        "instructions": data.instructions.strip(),
    }


def _template_items(actor: Any, template: Any) -> list[dict[str, Any]]:
    """The values of a template's items the actor may prescribe now; the others are left out."""
    scope = council_scope(actor=actor)
    found = []
    for entry in template.items[:RX_ITEM_LIMIT]:
        try:
            found.append(_rx_item_values(actor, _template_input(entry), scope))
        except (InvalidInput, Forbidden, KeyError, TypeError, ValueError, ArithmeticError):
            continue
    return found


def _readable_rx_templates(actor: Any, action: str = "read") -> Any:
    from django.db.models import Q

    from .models import PrescriptionTemplate

    rows = policies.workspace_queryset(PrescriptionTemplate, actor=actor, action=action)
    return rows.filter(Q(author__isnull=True) | Q(author_id=actor.pk))


class PrescriptionService(ServiceAPI):
    """Prescriptions of supplements and formulas (RF-25, RF-28): never an item out of the actor's council scope."""

    app_label = APP_LABEL

    @service_method(read_only=False, since="0.1.0")
    def draft(
        self,
        *,
        actor: Any,
        chart_id: UUID,
        encounter_id: UUID | None = None,
        template_id: UUID | None = None,
        idempotency_key: str,
        training_phase_id: UUID | None = None,
    ) -> PrescriptionInfo:
        """Start a draft prescription of the chart's patient, optionally from a protocol template; the template's items
        out of the actor's scope are left out (``skipped`` counts them).

        Autorização: alteração no espaço **e** no prontuário; com ``encounter_id``, leitura do atendimento.
        With ``training_phase_id`` (#95) the prescription is linked to a phase of a periodization of the chart.
        Erros: NotFound (prontuário, atendimento de outro prontuário, modelo ilegível, fase de outro
        prontuário); Forbidden.
        Efeitos: grava o rascunho com o código da sequência; a mesma chave devolve o já criado.
        """
        from django.utils import timezone

        from applications.med_patients.service_api import PatientService
        from applications.med_records.service_api import RecordsService
        from skeleton.service_api.sequences import SequenceService

        from .assessments import age_of
        from .models import PrescriptionItem, SupplementPrescription
        from .registration import PRESCRIPTION_SEQUENCE

        key = common.key(idempotency_key)
        container, chart = policies.require_clinical_create(SupplementPrescription, actor=actor, chart_id=chart_id)
        sysid = common.deterministic_id("prescription", actor, key)
        existing = SupplementPrescription.objects.filter(pk=sysid).first()
        if existing is not None:
            return _rx_info(actor, existing)
        encounter = None
        if encounter_id is not None:
            encounter = RecordsService().encounter(actor=actor, encounter_id=encounter_id).header
            if encounter.chart_id != chart.sysid:
                raise NotFound()
        template = None
        if template_id is not None:
            template = _readable_rx_templates(actor).filter(pk=as_uuid(template_id, field="template_id")).first()
            if template is None:
                raise NotFound()
        phase = _phase_of_chart(actor, training_phase_id, chart.sysid)
        patient = PatientService().get(actor=actor, patient_id=chart.patient_id)
        _days, months = age_of(patient.birth_date, common.today(actor)) if patient.birth_date else (0, 0)
        row = SupplementPrescription(
            sysid=sysid,
            organization_id=container.organization_id,
            workspace=container,
            chart_id=chart.sysid,
            archive_id=chart.archive_id,
            patient_id=chart.patient_id,
            code=SequenceService().next_number(actor=actor, key=PRESCRIPTION_SEQUENCE).formatted,
            author_id=actor.pk,
            encounter_id=encounter.sysid if encounter else None,
            protocol=template,
            age_months=months,
            training_phase=phase,
        )
        row.save()
        skipped = 0
        if template is not None:
            found = _template_items(actor, template)
            skipped = min(len(template.items), RX_ITEM_LIMIT) - len(found)
            for position, values in enumerate(found, start=1):
                PrescriptionItem(
                    organization_id=row.organization_id, prescription=row, position=position, **values
                ).save()
        _touch_profile(actor, chart.sysid, timezone.now())
        return _rx_info(actor, row, skipped=skipped)

    @service_method(read_only=True, since="0.1.0")
    def prescription(self, *, actor: Any, prescription_id: UUID) -> PrescriptionInfo:
        """One prescription with its items, the dose alerts and whether each item is in the actor's scope.

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound.
        Efeitos: grava a leitura na trilha do prontuário (janela de 5 minutos do Core).
        """
        from applications.med_records.service_api import RecordsService

        from .models import SupplementPrescription

        row = policies.clinical_row(
            SupplementPrescription, actor=actor, row_id=prescription_id, field="prescription_id"
        )
        RecordsService().record_read(
            actor=actor,
            chart_id=row.chart_id,
            target_app=APP_LABEL,
            target_table="med_nutrition.supplementprescription",
            target_id=row.pk,
            via="page_med_nutrition_prescription",
        )
        return _rx_info(actor, row)

    @service_method(read_only=True, since="0.1.0")
    def prescriptions(self, *, actor: Any, chart_id: UUID) -> tuple[PrescriptionHeader, ...]:
        """The prescriptions of the chart, newest first (the last 200), each with the names of its items.

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: nenhum.
        """
        from .models import PrescriptionItem, SupplementPrescription

        policies.require_workspace(actor)
        rows = policies.clinical_queryset(SupplementPrescription, actor=actor, action="read", chart_id=chart_id)
        found = list(rows.order_by("-created_at", "sysid")[:200])
        names: dict[UUID, list[str]] = {}
        if found:
            for item in policies.child_queryset(
                PrescriptionItem, actor=actor, action="read", field="prescription", parents=[row.pk for row in found]
            ).order_by("position", "sysid"):
                names.setdefault(item.prescription_id, []).append(item.display_name)
        return tuple(_rx_header(row, tuple(names.get(row.pk, ()))) for row in found)

    @service_method(read_only=False, since="0.4.0")
    def apply_template(
        self, *, actor: Any, prescription_id: UUID, template_id: UUID, expected_revision: int
    ) -> PrescriptionInfo:
        """Put the items of a template after the ones of the actor's draft; the ones out of the actor's scope are left
        out (``skipped`` counts them).

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho; leitura do modelo (o pessoal,
        só o autor); o escopo do conselho do ator.
        Erros: NotFound; Forbidden; Conflict("full") quando os itens passariam de 30; Conflict("issued") ou
        Conflict("stale_revision").
        Efeitos: grava os itens e move a revisão da prescrição; o modelo de origem é só o de quem começou por ele.
        """
        from .models import PrescriptionItem
        from .plans import next_position

        row = _own_rx(actor, prescription_id, expected_revision)
        template = _readable_rx_templates(actor).filter(pk=as_uuid(template_id, field="template_id")).first()
        if template is None or not template.is_active:
            raise NotFound()
        found = _template_items(actor, template)
        if PrescriptionItem.objects.filter(prescription=row).count() + len(found) > RX_ITEM_LIMIT:
            raise Conflict("full", gettext("Com este modelo a prescrição passaria de 30 itens."))
        first = next_position(PrescriptionItem, prescription=row)
        for offset, values in enumerate(found):
            PrescriptionItem(
                organization_id=row.organization_id, prescription=row, position=first + offset, **values
            ).save()
        row.save(update_fields={"updated_at"})
        return _rx_info(actor, row, skipped=min(len(template.items), RX_ITEM_LIMIT) - len(found))

    @service_method(read_only=False, since="0.1.0")
    def add_item(
        self, *, actor: Any, prescription_id: UUID, data: PrescriptionItemInput, expected_revision: int
    ) -> PrescriptionInfo:
        """Add a product or a formula to the actor's draft.

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho; o escopo do conselho do ator.
        Erros: NotFound; Forbidden; Forbidden("council_scope") para categoria, tipo ou ingrediente fora do escopo
        (injetável só com CRM ativo; CRN só o que a organização liberou); InvalidInput em ``product_id``,
        ``category``, ``display_name``, ``formula.<código>``, ``quantity``, ``times_per_day``, ``duration_days``,
        ``unit_label``, ``route`` ou ``instructions``; Conflict("full") acima de 30 itens; Conflict("issued") ou
        Conflict("stale_revision").
        Efeitos: grava o item (o produto fotografado) e move a revisão da prescrição.
        """
        from .models import PrescriptionItem
        from .plans import next_position

        row = _own_rx(actor, prescription_id, expected_revision)
        values = _rx_item_values(actor, data, council_scope(actor=actor))
        if PrescriptionItem.objects.filter(prescription=row).count() >= RX_ITEM_LIMIT:
            raise Conflict("full", gettext("A prescrição chegou ao limite de 30 itens."))
        PrescriptionItem(
            organization_id=row.organization_id,
            prescription=row,
            position=next_position(PrescriptionItem, prescription=row),
            **values,
        ).save()
        row.save(update_fields={"updated_at"})
        return _rx_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def update_item(
        self, *, actor: Any, prescription_id: UUID, item_id: UUID, data: PrescriptionItemInput, expected_revision: int
    ) -> PrescriptionInfo:
        """Replace an item of the actor's draft, with the same checks as ``add_item``.

        Autorização: como em ``add_item``.
        Erros: NotFound (inclusive item de outra prescrição); os de ``add_item``.
        Efeitos: grava o item e move a revisão da prescrição.
        """
        from .models import PrescriptionItem

        row = _own_rx(actor, prescription_id, expected_revision)
        item = PrescriptionItem.objects.filter(prescription=row, pk=as_uuid(item_id, field="item_id")).first()
        if item is None:
            raise NotFound()
        values = _rx_item_values(actor, data, council_scope(actor=actor))
        common.apply_changes(item, values)
        row.save(update_fields={"updated_at"})
        return _rx_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def remove_item(
        self, *, actor: Any, prescription_id: UUID, item_id: UUID, expected_revision: int
    ) -> PrescriptionInfo:
        """Remove an item of the actor's draft (logical deletion).

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; Conflict("issued") ou Conflict("stale_revision").
        Efeitos: exclusão lógica e revisão movida.
        """
        from .models import PrescriptionItem

        row = _own_rx(actor, prescription_id, expected_revision)
        item = PrescriptionItem.objects.filter(prescription=row, pk=as_uuid(item_id, field="item_id")).first()
        if item is None:
            raise NotFound()
        item.delete()
        row.save(update_fields={"updated_at"})
        return _rx_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def set_guidance(
        self, *, actor: Any, prescription_id: UUID, patient_guidance: str, expected_revision: int
    ) -> PrescriptionInfo:
        """The guidance to the patient printed with the prescription.

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput acima de 2000 caracteres; Conflict("issued") ou
        Conflict("stale_revision").
        Efeitos: grava o texto e move a revisão.
        """
        if not isinstance(patient_guidance, str) or len(patient_guidance) > TEXT_LIMIT:
            raise InvalidInput({"patient_guidance": [gettext("Use até 2000 caracteres.")]})
        row = _own_rx(actor, prescription_id, expected_revision)
        if not common.apply_changes(row, {"patient_guidance": patient_guidance.strip()}):
            row.save(update_fields={"updated_at"})
        return _rx_info(actor, row)

    @service_method(read_only=False, since="0.1.0")
    def issue(
        self, *, actor: Any, prescription_id: UUID, acknowledge_alerts: bool = False, expected_revision: int
    ) -> PrescriptionInfo:
        """Issue the actor's draft as a document of the chart (``med_nutrition.supplement_prescription``) with the
        canonical text naming the author's council and state, photographing the version of the selection; seal it.

        Autorização: alteração no espaço **e** no prontuário; só o autor do rascunho; o escopo do conselho de novo.
        Erros: NotFound; Forbidden; Forbidden("council_scope") com item que saiu do escopo; Conflict("empty") sem
        itens; Conflict("professional_required") sem ficha ativa com conselho; Conflict("dose_alerts") com dose
        acima da UL sem ``acknowledge_alerts``; Conflict("issued") ou Conflict("stale_revision").
        Efeitos: cria e emite o documento pelo Core, sela a prescrição e publica
        ``med_nutrition.prescription_issued`` (código, prontuário, paciente, situação, documento).
        """
        from django.utils import timezone

        from applications.med_records.service_api import RecordsService
        from applications.med_scheduling.service_api import SchedulingService
        from skeleton.records.sealing import seal_record
        from skeleton.service_api.events import EventService

        from .council import item_allowed
        from .models import SupplementPrescription
        from .prescriptions import alerts, formula, items_of, prescription_text, seal_payload
        from .registration import PRESCRIPTION_DOCUMENT

        if type(acknowledge_alerts) is not bool:
            raise InvalidInput({"acknowledge_alerts": [gettext("Informe sim ou não.")]})
        row = _own_rx(actor, prescription_id, expected_revision)
        items = items_of(row)
        if not items:
            raise Conflict("empty", gettext("Inclua ao menos um item antes de emitir."))
        professional = SchedulingService().my_professional(actor=actor)
        if professional is None or not professional.is_active or not professional.council_label:
            raise Conflict("professional_required", gettext("Só um profissional com conselho cadastrado emite."))
        scope = council_scope(actor=actor)
        for item in items:
            codes = tuple(code for code, _a, _u in formula(item))
            if not item_allowed(scope, category=item.category, kind=item.kind, ingredients=codes):
                raise Forbidden(
                    gettext("A prescrição tem item fora do que você pode prescrever."), code="council_scope"
                )
        catalog = ingredient_catalog(actor=actor)
        found = alerts(row, items, catalog=catalog)
        if found and not acknowledge_alerts:
            raise Conflict(
                "dose_alerts", gettext("Há dose acima do limite superior ou fora da faixa: confirme que está ciente.")
            )
        token = _scope_version(list(_selection_rows(actor))).token
        records = RecordsService()
        body = prescription_text(
            row, author_name=professional.display_name, council_label=professional.council_label, catalog=catalog
        )
        draft = records.draft_document(
            actor=actor,
            chart_id=row.chart_id,
            kind=PRESCRIPTION_DOCUMENT,
            title=gettext("Prescrição de suplementos %(code)s") % {"code": row.code},
            body=body,
            encounter_id=row.encounter_id,
            idempotency_key=f"rx-{row.pk}",
        )
        issued = draft
        if not draft.header.issued:
            issued = records.issue_document(
                actor=actor, document_id=draft.header.sysid, expected_revision=draft.header.revision
            )
        common.apply_changes(
            row,
            {
                "status": SupplementPrescription.Status.ISSUED,
                "issued_at": timezone.now(),
                "document_id": issued.header.sysid,
                "council": (professional.council or "").lower(),
                "council_label": professional.council_label,
                "scope_token": token,
                "acknowledged_alerts": sorted(alert.ingredient for alert in found),
            },
        )
        current = SupplementPrescription.objects.get(pk=row.pk)
        sealed = seal_record(current, user=actor, expected_revision=current.revision, extra=seal_payload(current))
        EventService().publish(
            actor=actor,
            event_type="med_nutrition.prescription_issued",
            record_id=sealed.pk,
            data=(
                ("code", sealed.code),
                ("chart", str(sealed.chart_id)),
                ("patient", str(sealed.patient_id)),
                ("status", sealed.status),
                ("document", str(sealed.document_id)),
            ),
        )
        _touch_profile(actor, sealed.chart_id, timezone.now())
        return _rx_info(actor, sealed)

    @service_method(read_only=False, since="0.1.0")
    def supersede(self, *, actor: Any, prescription_id: UUID, idempotency_key: str) -> PrescriptionInfo:
        """A new draft from an issued prescription, with the items still in the actor's scope (``skipped`` counts the
        others).

        Autorização: leitura da prescrição e alteração no espaço **e** no prontuário.
        Erros: NotFound; Forbidden; Conflict("draft") para rascunho.
        Efeitos: grava o rascunho novo com ``supersedes``; a mesma chave devolve o já criado.
        """
        from django.utils import timezone

        from skeleton.service_api.sequences import SequenceService

        from .council import item_allowed
        from .models import PrescriptionItem, SupplementPrescription
        from .prescriptions import formula, items_of
        from .registration import PRESCRIPTION_SEQUENCE

        old = policies.clinical_row(
            SupplementPrescription, actor=actor, row_id=prescription_id, field="prescription_id"
        )
        if old.sealed_at is None:
            raise Conflict("draft", gettext("Altere o próprio rascunho; só uma prescrição emitida vira uma nova."))
        key = common.key(idempotency_key)
        container, chart = policies.require_clinical_create(SupplementPrescription, actor=actor, chart_id=old.chart_id)
        sysid = common.deterministic_id("prescription", actor, key)
        existing = SupplementPrescription.objects.filter(pk=sysid).first()
        if existing is not None:
            return _rx_info(actor, existing)
        row = SupplementPrescription(
            sysid=sysid,
            organization_id=container.organization_id,
            workspace=container,
            chart_id=chart.sysid,
            archive_id=chart.archive_id,
            patient_id=chart.patient_id,
            code=SequenceService().next_number(actor=actor, key=PRESCRIPTION_SEQUENCE).formatted,
            author_id=actor.pk,
            supersedes=old,
            patient_guidance=old.patient_guidance,
            age_months=old.age_months,
        )
        row.save()
        scope = council_scope(actor=actor)
        skipped = 0
        position = 0
        for item in items_of(old):
            codes = tuple(code for code, _a, _u in formula(item))
            if not item_allowed(scope, category=item.category, kind=item.kind, ingredients=codes):
                skipped += 1
                continue
            position += 1
            PrescriptionItem(
                organization_id=row.organization_id,
                prescription=row,
                position=position,
                **{
                    name: getattr(item, name)
                    for name in (
                        "category",
                        "kind",
                        "product_ref",
                        "display_name",
                        "formula",
                        "quantity",
                        "unit_label",
                        "times_per_day",
                        "duration_days",
                        "route",
                        "instructions",
                    )
                },
            ).save()
        _touch_profile(actor, chart.sysid, timezone.now())
        return _rx_info(actor, row, skipped=skipped)

    @service_method(read_only=True, since="0.1.0")
    def templates(self, *, actor: Any, include_inactive: bool = False) -> tuple[PrescriptionTemplateInfo, ...]:
        """The clinic's prescription templates and the actor's own personal ones, by protocol and name.

        Autorização: leitura do espaço.
        Erros: nenhum (sem leitura, a lista vem vazia).
        Efeitos: nenhum.
        """
        rows = _readable_rx_templates(actor)
        if not include_inactive:
            rows = rows.filter(is_active=True)
        return tuple(_rx_template_info(row) for row in rows.order_by("protocol", "name", "sysid")[:200])

    @service_method(read_only=False, since="0.1.0")
    def create_template(
        self,
        *,
        actor: Any,
        prescription_id: UUID,
        name: str,
        protocol: str = "other",
        personal: bool = False,
        idempotency_key: str,
    ) -> PrescriptionTemplateInfo:
        """A protocol template from a prescription: its items and posology, nothing of the patient.

        Autorização: leitura da prescrição (espaço **e** prontuário) e criação de modelo no espaço.
        Erros: NotFound; Forbidden; InvalidInput em ``name``, ``protocol`` ou ``personal``.
        Efeitos: grava o modelo; a mesma chave devolve o já criado.
        """
        from .models import PrescriptionTemplate, SupplementPrescription
        from .prescriptions import items_of

        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
            raise InvalidInput({"name": [gettext("Dê um nome ao modelo (até 120 caracteres).")]})
        if protocol not in PrescriptionTemplate.Protocol.values:
            raise InvalidInput({"protocol": [gettext("Escolha o protocolo.")]})
        if type(personal) is not bool:
            raise InvalidInput({"personal": [gettext("Informe sim ou não.")]})
        key = common.key(idempotency_key)
        source = policies.clinical_row(
            SupplementPrescription, actor=actor, row_id=prescription_id, field="prescription_id"
        )
        container = policies.require_workspace_create(PrescriptionTemplate, actor=actor)
        sysid = common.deterministic_id("rx-template", actor, key)
        row = PrescriptionTemplate.objects.filter(pk=sysid).first()
        if row is None:
            row = PrescriptionTemplate(
                sysid=sysid,
                organization_id=container.organization_id,
                workspace=container,
                name=name.strip(),
                protocol=protocol,
                author_id=actor.pk if personal else None,
                items=[
                    {
                        "product_ref": item.product_ref,
                        "category": item.category,
                        "display_name": item.display_name,
                        "formula": item.formula,
                        "quantity": str(item.quantity),
                        "unit_label": item.unit_label,
                        "times_per_day": item.times_per_day,
                        "duration_days": item.duration_days,
                        "route": item.route,
                        "instructions": item.instructions,
                    }
                    for item in items_of(source)
                ],
            )
            row.save()
        return _rx_template_info(row)


def _rx_template_info(row: Any) -> PrescriptionTemplateInfo:
    return PrescriptionTemplateInfo(
        row.pk, row.name, row.protocol, row.author_id is not None, len(row.items), row.is_active, row.revision
    )


def _template_input(entry: dict[str, Any]) -> PrescriptionItemInput:
    product = entry.get("product_ref") or None
    return PrescriptionItemInput(
        product_id=UUID(product) if product else None,
        category=entry.get("category", ""),
        display_name=entry.get("display_name", ""),
        formula=tuple((item["code"], Decimal(item["amount"]), item["unit"]) for item in entry.get("formula", [])),
        quantity=Decimal(str(entry.get("quantity", "1"))),
        unit_label=entry.get("unit_label", ""),
        times_per_day=int(entry.get("times_per_day", 1)),
        duration_days=entry.get("duration_days"),
        route=entry.get("route", ""),
        instructions=entry.get("instructions", ""),
    )


# ============================================================================ photographs of evolution (#93)

PHOTO_TYPES = ((b"\x89PNG\r\n\x1a\n", "png", "image/png"), (b"\xff\xd8\xff", "jpg", "image/jpeg"))
PHOTO_POSES = ("front", "side", "back")


@dataclass(frozen=True, slots=True)
class PhotoInfo:
    """A photograph of evolution: the reference of the chart's attachment, never the file."""

    sysid: UUID
    chart_id: UUID
    attachment_id: UUID
    pose: str
    taken_on: date
    assessment_id: UUID | None
    note: str
    author_id: UUID
    is_active: bool
    revision: int


def _photo_info(row: Any) -> PhotoInfo:
    return PhotoInfo(
        row.sysid,
        row.chart_id,
        row.attachment_id,
        row.pose,
        row.taken_on,
        row.assessment_id,
        row.note,
        row.author_id,
        row.is_active,
        row.revision,
    )


def _photo_kind(stream: Any) -> tuple[str, str]:
    """The extension and the type proven by the first bytes: only PNG and JPEG are photographs here."""
    try:
        head = stream.read(8)
        stream.seek(0)
    except (AttributeError, OSError):
        head = b""
    for magic, extension, content_type in PHOTO_TYPES:
        if isinstance(head, bytes) and head.startswith(magic):
            return extension, content_type
    raise InvalidInput({"file": [gettext("Envie uma foto em JPEG ou PNG.")]})


class PhotoService(ServiceAPI):
    """Photographs of evolution by pose (RF-13): the file is an attachment of the chart in the Core."""

    @service_method(read_only=False, since="0.2.0")
    def add_photo(
        self,
        *,
        actor: Any,
        chart_id: UUID,
        pose: str,
        taken_on: date,
        stream: Any,
        assessment_id: UUID | None = None,
        note: str = "",
        idempotency_key: str,
    ) -> PhotoInfo:
        """Attach a photograph to the chart (by the Core) and keep its reference, pose and date.

        The file name is made here (``evolucao-<pose>.<ext>``): nothing of the uploaded name, never a
        personal datum. The type is proven by the first bytes (JPEG or PNG); the Core proves it again and
        applies its size limit.
        Autorização: alteração no espaço **e** no prontuário (o anexo exige alteração no arquivo).
        Erros: NotFound; Forbidden; InvalidInput em ``pose``, ``taken_on`` (data futura), ``assessment_id``
        (de outro prontuário), ``note`` ou ``file`` (tipo ou tamanho, também os do Core).
        Efeitos: grava o anexo no prontuário e a referência; a mesma chave do mesmo ator devolve a já criada.
        """
        from django.utils import timezone

        from applications.med_records.service_api import RecordsService

        from .models import Assessment, EvolutionPhoto

        errors: dict[str, list[str]] = {}
        if pose not in PHOTO_POSES:
            errors["pose"] = [gettext("Escolha frente, perfil ou costas.")]
        if not isinstance(taken_on, date) or isinstance(taken_on, datetime) or taken_on > common.today(actor):
            errors["taken_on"] = [gettext("Informe uma data até hoje.")]
        if not isinstance(note, str) or len(note) > 200:
            errors["note"] = [gettext("Use até 200 caracteres.")]
        if errors:
            raise InvalidInput(errors)
        key = common.key(idempotency_key)
        container, chart = policies.require_clinical_create(EvolutionPhoto, actor=actor, chart_id=chart_id)
        sysid = common.deterministic_id("photo", actor, key)
        existing = EvolutionPhoto.objects.filter(pk=sysid).first()
        if existing is not None:
            return _photo_info(existing)
        if assessment_id is not None:
            try:
                assessment = policies.clinical_row(Assessment, actor=actor, row_id=assessment_id, field="assessment_id")
            except NotFound:
                assessment = None
            if assessment is None or assessment.chart_id != chart.sysid:
                raise InvalidInput({"assessment_id": [gettext("Escolha uma avaliação deste prontuário.")]})
        extension, content_type = _photo_kind(stream)
        attachment = RecordsService().attach_to_chart(
            actor=actor,
            chart_id=chart.sysid,
            filename=f"evolucao-{pose}.{extension}",
            stream=stream,
            content_type=content_type,
        )
        row = EvolutionPhoto(
            sysid=sysid,
            organization_id=container.organization_id,
            workspace=container,
            chart_id=chart.sysid,
            archive_id=chart.archive_id,
            patient_id=chart.patient_id,
            attachment_id=attachment.sysid,
            pose=pose,
            taken_on=taken_on,
            assessment_id=assessment_id,
            note=note.strip(),
            author_id=actor.pk,
        )
        row.save()
        _touch_profile(actor, chart.sysid, timezone.now())
        return _photo_info(row)

    @service_method(read_only=True, since="0.2.0")
    def photos(self, *, actor: Any, chart_id: UUID, include_inactive: bool = False) -> tuple[PhotoInfo, ...]:
        """The photographs of the chart, newest date first (the last 300).

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: nenhum (a leitura de cada foto vai para a trilha em ``photo_url``).
        """
        from .models import EvolutionPhoto

        policies.require_workspace(actor)
        rows = policies.clinical_queryset(EvolutionPhoto, actor=actor, action="read", chart_id=chart_id)
        if not include_inactive:
            rows = rows.filter(is_active=True)
        return tuple(_photo_info(row) for row in rows.order_by("-taken_on", "pose", "sysid")[:300])

    @service_method(read_only=True, since="0.2.0")
    def photo_url(self, *, actor: Any, photo_id: UUID) -> str:
        """The authorized address of the photograph's file (the Core re-authorizes each download).

        Autorização: leitura do espaço **e** do prontuário, e a do anexo pelo Core.
        Erros: NotFound (também para o anexo que o Core não serve mais).
        Efeitos: grava a leitura da foto na trilha do prontuário; o Core grava o download.
        """
        from applications.med_records.service_api import RecordsService

        from . import trail
        from .models import EvolutionPhoto

        row = policies.clinical_row(EvolutionPhoto, actor=actor, row_id=photo_id, field="photo_id")
        trail.record(
            actor, chart_id=row.chart_id, table="evolutionphoto", target_id=row.pk, via="page_med_nutrition_photos"
        )
        return RecordsService().attachment_url(actor=actor, attachment_id=row.attachment_id, chart_id=row.chart_id)

    @service_method(read_only=False, since="0.2.0")
    def withdraw_photo(self, *, actor: Any, photo_id: UUID, expected_revision: int) -> PhotoInfo:
        """Take the photograph out of the comparison, with CAS; the attachment stays in the chart.

        Autorização: alteração no espaço **e** no prontuário.
        Erros: NotFound; Forbidden; Conflict("stale_revision").
        Efeitos: marca a linha (``is_active``); nada é apagado.
        """
        from .models import EvolutionPhoto

        row = policies.clinical_row(
            EvolutionPhoto, actor=actor, row_id=photo_id, field="photo_id", write=True, lock=True
        )
        common.check_revision(row, expected_revision)
        common.apply_changes(row, {"is_active": False})
        return _photo_info(row)


# ============================================================================ training periodization (#95)

PHASE_LIMIT = 24


@dataclass(frozen=True, slots=True)
class PhaseInput:
    """A phase typed by the professional: the targets per kilogram and the energy are all optional."""

    label: str
    kind: str
    starts_on: date
    ends_on: date
    target_kcal: int | None = None
    protein_g_per_kg: Decimal | None = None
    carbohydrate_g_per_kg: Decimal | None = None
    lipid_g_per_kg: Decimal | None = None
    notes: str = ""


@dataclass(frozen=True, slots=True)
class PhaseInfo:
    sysid: UUID
    label: str
    kind: str
    starts_on: date
    ends_on: date
    target_kcal: int | None
    protein_g_per_kg: Decimal | None
    carbohydrate_g_per_kg: Decimal | None
    lipid_g_per_kg: Decimal | None
    notes: str
    current: bool


@dataclass(frozen=True, slots=True)
class PeriodizationInfo:
    sysid: UUID
    chart_id: UUID
    patient_id: UUID
    title: str
    notes: str
    author_id: UUID
    is_active: bool
    revision: int
    writable: bool
    phases: tuple[PhaseInfo, ...]


def _phase_of_chart(actor: Any, phase_id: object, chart_id: UUID) -> Any:
    """The phase of a periodization of ``chart_id`` the actor reads, or ``None`` without ``phase_id``."""
    from .models import TrainingPeriodization, TrainingPhase

    if phase_id is None:
        return None
    pk = as_uuid(phase_id, field="training_phase_id")
    periodizations = policies.clinical_queryset(TrainingPeriodization, actor=actor, action="read", chart_id=chart_id)
    phase = (
        policies.child_queryset(
            TrainingPhase,
            actor=actor,
            action="read",
            field="periodization",
            parents=periodizations.values_list("pk", flat=True),
        )
        .filter(pk=pk)
        .first()
    )
    if phase is None:
        raise NotFound()
    return phase


def _phases_of(row: Any) -> list[Any]:
    from .models import TrainingPhase

    return list(TrainingPhase.objects.filter(periodization=row).order_by("starts_on", "sysid"))


def _periodization_info(
    actor: Any, row: Any, writable: bool | None = None, phases: list[Any] | None = None
) -> PeriodizationInfo:
    """``phases`` comes from who reads many periodizations, which must not read them one by one."""
    today = common.today(actor)
    if writable is None:
        writable = (
            policies.clinical_queryset(type(row), actor=actor, action="update", chart_id=row.chart_id)
            .filter(pk=row.pk)
            .exists()
        )
    return PeriodizationInfo(
        row.sysid,
        row.chart_id,
        row.patient_id,
        row.title,
        row.notes,
        row.author_id,
        row.is_active,
        row.revision,
        writable,
        tuple(
            PhaseInfo(
                phase.sysid,
                phase.label,
                phase.kind,
                phase.starts_on,
                phase.ends_on,
                phase.target_kcal,
                phase.protein_g_per_kg,
                phase.carbohydrate_g_per_kg,
                phase.lipid_g_per_kg,
                phase.notes,
                phase.starts_on <= today <= phase.ends_on,
            )
            for phase in (phases if phases is not None else _phases_of(row))
        ),
    )


def _clean_title(title: object, notes: object) -> tuple[str, str]:
    errors: dict[str, list[str]] = {}
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 120:
        errors["title"] = [gettext("Use de 1 a 120 caracteres.")]
    if not isinstance(notes, str) or len(notes) > 4000:
        errors["notes"] = [gettext("Use até 4.000 caracteres.")]
    if errors:
        raise InvalidInput(errors)
    return str(title).strip(), str(notes).strip()


def _clean_phase(data: object) -> dict[str, Any]:
    from .calc.periodization import KCAL_RANGE, PER_KG_MAXIMUM
    from .models import TrainingPhase

    if not isinstance(data, PhaseInput):
        raise InvalidInput({"phase": [gettext("Informe a fase.")]})
    errors: dict[str, list[str]] = {}
    if not isinstance(data.label, str) or not data.label.strip() or len(data.label.strip()) > 80:
        errors["label"] = [gettext("Use de 1 a 80 caracteres.")]
    if data.kind not in TrainingPhase.Kind.values:
        errors["kind"] = [gettext("Escolha o tipo da fase.")]
    for name in ("starts_on", "ends_on"):
        value = getattr(data, name)
        if not isinstance(value, date) or isinstance(value, datetime):
            errors[name] = [gettext("Informe a data.")]
    if "starts_on" not in errors and "ends_on" not in errors and data.ends_on < data.starts_on:
        errors["ends_on"] = [gettext("O fim vem depois do início.")]
    low, high = KCAL_RANGE
    if data.target_kcal is not None and (type(data.target_kcal) is not int or not low <= data.target_kcal <= high):
        errors["target_kcal"] = [gettext("Use de 300 a 10.000 kcal.")]
    for name, maximum in PER_KG_MAXIMUM.items():
        value = getattr(data, name)
        if value is None:
            continue
        if not isinstance(value, Decimal) or not value.is_finite() or not 0 < value <= maximum:
            errors[name] = [gettext("Use um valor acima de 0 e até %(max)s g/kg.") % {"max": maximum}]
        elif value != value.quantize(Decimal("0.01")):
            errors[name] = [gettext("Use até duas casas decimais.")]
    if not isinstance(data.notes, str) or len(data.notes) > 500:
        errors["notes"] = [gettext("Use até 500 caracteres.")]
    if errors:
        raise InvalidInput(errors)
    return {
        "label": data.label.strip(),
        "kind": data.kind,
        "starts_on": data.starts_on,
        "ends_on": data.ends_on,
        "target_kcal": data.target_kcal,
        "protein_g_per_kg": data.protein_g_per_kg,
        "carbohydrate_g_per_kg": data.carbohydrate_g_per_kg,
        "lipid_g_per_kg": data.lipid_g_per_kg,
        "notes": data.notes.strip(),
    }


def _check_overlap(row: Any, values: dict[str, Any], skip: Any = None) -> None:
    for phase in _phases_of(row):
        if phase.pk == skip:
            continue
        if phase.starts_on <= values["ends_on"] and values["starts_on"] <= phase.ends_on:
            raise InvalidInput(
                {"starts_on": [gettext("As datas cruzam com a fase %(label)s.") % {"label": phase.label}]}
            )


def _writable_periodization(actor: Any, periodization_id: object, expected_revision: object) -> Any:
    from .models import TrainingPeriodization

    row = policies.clinical_row(
        TrainingPeriodization,
        actor=actor,
        row_id=periodization_id,
        field="periodization_id",
        write=True,
        lock=True,
    )
    common.check_revision(row, expected_revision)
    return row


def _bump(row: Any) -> None:
    """A change of a phase is a change of the periodization: its revision is the CAS of the whole."""
    row.save(update_fields={"title"})


class PeriodizationService(ServiceAPI):
    """The training periodization of a patient with phases and the professional's targets (RF-34)."""

    @service_method(read_only=False, since="0.2.0")
    def create(
        self, *, actor: Any, chart_id: UUID, title: str, notes: str = "", idempotency_key: str
    ) -> PeriodizationInfo:
        """Create a periodization of the chart's patient, without phases.

        Autorização: alteração no espaço **e** no prontuário.
        Erros: NotFound; Forbidden; InvalidInput em ``title`` ou ``notes``.
        Efeitos: grava a periodização; a mesma chave do mesmo ator devolve a já criada.
        """
        from django.utils import timezone

        from .models import TrainingPeriodization

        clean_title, clean_notes = _clean_title(title, notes)
        key = common.key(idempotency_key)
        container, chart = policies.require_clinical_create(TrainingPeriodization, actor=actor, chart_id=chart_id)
        sysid = common.deterministic_id("periodization", actor, key)
        existing = TrainingPeriodization.objects.filter(pk=sysid).first()
        if existing is not None:
            return _periodization_info(actor, existing, writable=True)
        row = TrainingPeriodization(
            sysid=sysid,
            organization_id=container.organization_id,
            workspace=container,
            chart_id=chart.sysid,
            archive_id=chart.archive_id,
            patient_id=chart.patient_id,
            title=clean_title,
            notes=clean_notes,
            author_id=actor.pk,
        )
        row.save()
        _touch_profile(actor, chart.sysid, timezone.now())
        return _periodization_info(actor, row, writable=True)

    @service_method(read_only=True, since="0.2.0")
    def periodizations(self, *, actor: Any, chart_id: UUID) -> tuple[PeriodizationInfo, ...]:
        """The periodizations of the chart with their phases, newest first (the last 50).

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: nenhum.
        """
        from .models import TrainingPeriodization, TrainingPhase

        policies.require_workspace(actor)
        rows = policies.clinical_queryset(TrainingPeriodization, actor=actor, action="read", chart_id=chart_id)
        found = list(rows.order_by("-created_at", "sysid")[:50])
        writable: set[UUID] = set()
        phases: dict[UUID, list[Any]] = {}
        if found:
            if policies.clinical_chart(actor=actor, chart_id=chart_id).writable:
                changeable = policies.clinical_queryset(
                    TrainingPeriodization, actor=actor, action="update", chart_id=chart_id
                )
                writable = set(changeable.values_list("pk", flat=True))
            for phase in policies.child_queryset(
                TrainingPhase, actor=actor, action="read", field="periodization", parents=[row.pk for row in found]
            ).order_by("starts_on", "sysid"):
                phases.setdefault(phase.periodization_id, []).append(phase)
        return tuple(
            _periodization_info(actor, row, writable=row.pk in writable, phases=phases.get(row.pk, [])) for row in found
        )

    @service_method(read_only=True, since="0.2.0")
    def periodization(self, *, actor: Any, periodization_id: UUID) -> PeriodizationInfo:
        """One periodization with its phases; the read goes to the chart's trail.

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound.
        Efeitos: grava a leitura na trilha do prontuário.
        """
        from . import trail
        from .models import TrainingPeriodization

        row = policies.clinical_row(
            TrainingPeriodization, actor=actor, row_id=periodization_id, field="periodization_id"
        )
        trail.record(
            actor,
            chart_id=row.chart_id,
            table="trainingperiodization",
            target_id=row.pk,
            via="page_med_nutrition_periodization",
        )
        return _periodization_info(actor, row)

    @service_method(read_only=False, since="0.2.0")
    def update(
        self, *, actor: Any, periodization_id: UUID, title: str, notes: str = "", expected_revision: int
    ) -> PeriodizationInfo:
        """Change the title and the notes, with CAS.

        Autorização: alteração no espaço **e** no prontuário.
        Erros: NotFound; Forbidden; InvalidInput; Conflict("stale_revision").
        Efeitos: grava.
        """
        clean_title, clean_notes = _clean_title(title, notes)
        row = _writable_periodization(actor, periodization_id, expected_revision)
        common.apply_changes(row, {"title": clean_title, "notes": clean_notes})
        return _periodization_info(actor, row, writable=True)

    @service_method(read_only=False, since="0.2.0")
    def set_active(
        self, *, actor: Any, periodization_id: UUID, active: bool, expected_revision: int
    ) -> PeriodizationInfo:
        """End (or reopen) the periodization, with CAS; nothing is deleted.

        Autorização: alteração no espaço **e** no prontuário.
        Erros: NotFound; Forbidden; Conflict("stale_revision").
        Efeitos: marca a linha.
        """
        row = _writable_periodization(actor, periodization_id, expected_revision)
        common.apply_changes(row, {"is_active": bool(active)})
        return _periodization_info(actor, row, writable=True)

    @service_method(read_only=False, since="0.2.0")
    def add_phase(
        self, *, actor: Any, periodization_id: UUID, data: PhaseInput, expected_revision: int
    ) -> PeriodizationInfo:
        """Add a phase; its dates may not cross another phase's. The periodization's revision is the CAS.

        Autorização: alteração no espaço **e** no prontuário.
        Erros: NotFound; Forbidden; InvalidInput nos campos da fase (``starts_on`` quando cruza outra);
        Conflict("stale_revision") ou Conflict("too_many") acima de 24 fases.
        Efeitos: grava a fase e muda a revisão da periodização.
        """
        from .models import TrainingPhase

        values = _clean_phase(data)
        row = _writable_periodization(actor, periodization_id, expected_revision)
        if len(_phases_of(row)) >= PHASE_LIMIT:
            raise Conflict("too_many", gettext("Use até 24 fases."))
        _check_overlap(row, values)
        TrainingPhase(organization_id=row.organization_id, periodization=row, **values).save()
        _bump(row)
        return _periodization_info(actor, row, writable=True)

    @service_method(read_only=False, since="0.2.0")
    def update_phase(
        self, *, actor: Any, periodization_id: UUID, phase_id: UUID, data: PhaseInput, expected_revision: int
    ) -> PeriodizationInfo:
        """Change a phase, with the periodization's revision as CAS.

        Autorização: alteração no espaço **e** no prontuário.
        Erros: NotFound (fase de outra periodização); Forbidden; InvalidInput; Conflict("stale_revision").
        Efeitos: grava a fase e muda a revisão da periodização.
        """
        from .models import TrainingPhase

        values = _clean_phase(data)
        row = _writable_periodization(actor, periodization_id, expected_revision)
        phase = TrainingPhase.objects.filter(periodization=row, pk=as_uuid(phase_id, field="phase_id")).first()
        if phase is None:
            raise NotFound()
        _check_overlap(row, values, skip=phase.pk)
        common.apply_changes(phase, values)
        _bump(row)
        return _periodization_info(actor, row, writable=True)

    @service_method(read_only=False, since="0.2.0")
    def remove_phase(
        self, *, actor: Any, periodization_id: UUID, phase_id: UUID, expected_revision: int
    ) -> PeriodizationInfo:
        """Remove a phase (logical delete); a plan or prescription linked to it keeps the link.

        Autorização: alteração no espaço **e** no prontuário.
        Erros: NotFound; Forbidden; Conflict("stale_revision").
        Efeitos: exclusão lógica da fase; muda a revisão da periodização.
        """
        from .models import TrainingPhase

        row = _writable_periodization(actor, periodization_id, expected_revision)
        phase = TrainingPhase.objects.filter(periodization=row, pk=as_uuid(phase_id, field="phase_id")).first()
        if phase is None:
            raise NotFound()
        phase.delete()
        _bump(row)
        return _periodization_info(actor, row, writable=True)

    @service_method(read_only=True, since="0.2.0")
    def phase_targets(self, *, actor: Any, phase_id: UUID, chart_id: UUID) -> PhaseTargets | None:
        """The phase's targets in grams and kcal for the weight of the newest finalized assessment of the chart
        (``None`` without a weighed assessment): what "Novo plano" offers.

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound (fase de outro prontuário).
        Efeitos: nenhum.
        """
        from .calc.periodization import phase_targets

        phase = _phase_of_chart(actor, phase_id, chart_id)
        weights = [
            item
            for item in AssessmentService().assessments(actor=actor, chart_id=chart_id)
            if item.status == "final" and item.weight_kg is not None
        ]
        if not weights:
            return None
        newest = max(weights, key=lambda item: item.assessed_at)
        return phase_targets(
            newest.weight_kg,
            target_kcal=phase.target_kcal,
            protein_g_per_kg=phase.protein_g_per_kg,
            carbohydrate_g_per_kg=phase.carbohydrate_g_per_kg,
            lipid_g_per_kg=phase.lipid_g_per_kg,
        )
