"""Service API of the clinical nutrition app: the only module other apps may import (docs/service-api.md).

Every clinical method goes through ``policies.py``: the workspace **and** the patient's chart, read
by the records service. A chart the actor does not read answers ``NotFound``; one the actor only
reads answers ``Forbidden("chart_read_only")`` on writes.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.utils.translation import gettext

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound, ServiceAPI, as_uuid, service_method

from . import common, policies
from .council import CouncilScope, council_scope
from .models import (
    DietaryPattern,
    NutritionistScopeSelection,
    NutritionProfile,
    NutritionWorkspace,
    Restriction,
    ScopeCatalogItem,
)
from .registration import WORKSPACE_TABLE

APP_LABEL = "med_nutrition"
TEXT_LIMIT = 2000

__all__ = [
    "DriComparisonInfo",
    "SurveyHeader",
    "SurveyInfo",
    "SurveyItemInfo",
    "SurveyItemInput",
    "SurveyService",
    "EnergyInfo",
    "EnergyOption",
    "PregnancyInfo",
    "PregnancyInput",
    "PregnancyService",
    "AssessmentHeader",
    "AssessmentInfo",
    "AssessmentService",
    "CompositionInfo",
    "CouncilScope",
    "FinalizeResult",
    "GrowthInfo",
    "ProtocolOption",
    "NutritionService",
    "ProfileInfo",
    "ProfileInput",
    "ScopeItemInfo",
    "ScopeVersion",
    "WorkspaceInfo",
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


@dataclass(frozen=True, slots=True)
class ScopeItemInfo:
    kind: str
    code: str
    label: str
    group: str
    reference: str
    enabled: bool


@dataclass(frozen=True, slots=True)
class ScopeVersion:
    """The organization's selection as it stands: ``token`` changes on every change (CAS of the selection page and
    the snapshot of prescriptions and orders); ``decided_by_council_label`` and ``decided_at`` are of the last change."""

    token: str
    enabled_count: int
    decided_by_council_label: str
    decided_at: datetime | None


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
    return values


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

    @service_method(read_only=True, since="0.1.0")
    def workspace(self, *, actor: Any) -> WorkspaceInfo:
        """The clinic's clinical nutrition workspace.

        Autorização: leitura do espaço.
        Erros: NotFound sem espaço legível (ou sem configuração).
        Efeitos: nenhum.
        """
        row = policies.workspace(actor)
        return _workspace_info(row, writable=policies.workspace_writable(actor, row))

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
        policies.workspace(actor)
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
        policies.workspace(actor)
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
        policies.workspace(actor)
        enabled = set(_selection_rows(actor).filter(enabled=True).values_list("kind", "item_code"))
        rows = ScopeCatalogItem.objects.filter(is_current=True).order_by("kind", "group", "label", "code")
        return tuple(
            ScopeItemInfo(row.kind, row.code, row.label, row.group, row.reference, (row.kind, row.code) in enabled)
            for row in rows
        )

    @service_method(read_only=True, since="0.1.0")
    def scope_version(self, *, actor: Any) -> ScopeVersion:
        """The selection as it stands, to compare (CAS) and to photograph in a prescription or an order.

        Autorização: leitura do espaço.
        Erros: NotFound sem espaço legível.
        Efeitos: nenhum.
        """
        policies.workspace(actor)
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
        catalog = set(ScopeCatalogItem.objects.filter(is_current=True).values_list("kind", "code"))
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
        policies.workspace(actor)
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


@dataclass(frozen=True, slots=True)
class GrowthInfo:
    indicator: str
    reference: str
    value: Decimal
    zscore: Decimal
    percentile: Decimal
    classification: str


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


@dataclass(frozen=True, slots=True)
class FinalizeResult:
    """The sealed assessment and what happened to the summary in the encounter of the chart."""

    assessment: AssessmentInfo
    summary_saved: bool
    summary_reason: str


def _assessment_header(row: Any, weight: Decimal | None) -> AssessmentHeader:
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
    )


def _children(model: type, actor: Any, row: Any) -> Any:
    return policies.child_queryset(model, actor=actor, action="read", field="assessment", parents=[row.pk])


def _assessment_info(actor: Any, row: Any) -> AssessmentInfo:
    from .models import AnthropometricMeasure, BodyCompositionResult, GrowthAssessment

    measures = {item.measure: item.value for item in _children(AnthropometricMeasure, actor, row)}
    compositions = tuple(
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
        for item in _children(BodyCompositionResult, actor, row).order_by("protocol_code")
    )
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
        )
    return AssessmentInfo(
        _assessment_header(row, measures.get("weight_kg")),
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


def _touch_profile(actor: Any, chart_id: UUID, when: Any) -> None:
    """The last entry of the Nutri in the chart (retention guard, RN-13), kept on the nutrition profile."""
    profile = policies.clinical_queryset(NutritionProfile, actor=actor, action="update", chart_id=chart_id).first()
    if profile is not None and profile.last_entry_at < when:
        common.apply_changes(profile, {"last_entry_at": when})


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
    days, months = age_of(patient.birth_date, now.date()) if patient.birth_date else (0, 0)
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
        from .models import AnthropometricMeasure, Assessment

        policies.workspace(actor)
        rows = list(
            policies.clinical_queryset(Assessment, actor=actor, action="read", chart_id=chart_id).order_by(
                "-assessed_at", "sysid"
            )[:200]
        )
        weights = {
            item.assessment_id: item.value
            for item in policies.child_queryset(
                AnthropometricMeasure, actor=actor, action="read", field="assessment", parents=[row.pk for row in rows]
            ).filter(measure="weight_kg")
        }
        return tuple(_assessment_header(row, weights.get(row.pk)) for row in rows)

    @service_method(read_only=True, since="0.1.0")
    def protocols(self, *, actor: Any, assessment_id: UUID) -> tuple[ProtocolOption, ...]:
        """The body composition protocols with whether they apply to the assessment's measures, and why not.

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound.
        Efeitos: nenhum.
        """
        from .assessments import formula_values, measures_of
        from .calc.registry import available
        from .models import Assessment

        row = policies.clinical_row(Assessment, actor=actor, row_id=assessment_id, field="assessment_id")
        values = formula_values(row, measures_of(row))
        options = [*available("density", values), *available("fat_percent", values)]
        return tuple(
            ProtocolOption(item.spec.code, str(item.spec.label), item.available, item.reason or "", item.spec.checked)
            for item in sorted(options, key=lambda item: item.spec.code)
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


def _pregnancy_adjustment(row: Any) -> tuple[str, int, str] | None:
    """The energy added by the trimester of the assessment's pregnancy, as an identified clinical adjustment."""
    from django.utils import timezone

    from .calc.pregnancy import ENERGY, gestational_age
    from .models import PregnancyFollowUp

    if row.pregnancy_id is None:
        return None
    pregnancy = PregnancyFollowUp.objects.filter(pk=row.pregnancy_id).first()
    if pregnancy is None:
        return None
    age = gestational_age(
        on=timezone.localdate(row.assessed_at),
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
    from .calc.registry import available

    return tuple(
        EnergyOption(item.spec.code, str(item.spec.label), item.available, item.reason or "", item.spec.checked)
        for item in available("bmr", _energy_values(row, pa_level))
    )


def _set_energy(row: Any, **values: Any) -> None:
    from .calc.energy import INCLUDES_ACTIVITY, breakdown, mets_catalog
    from .calc.registry import FormulaError, get
    from .models import EnergyAssessment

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
    automatic = _pregnancy_adjustment(row)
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
        row = _own_draft(actor, assessment_id, expected_revision)
        _set_energy(
            row,
            bmr_formula=bmr_formula,
            activity_factor=factor,
            activities=activities,
            clinical_adjustments=clinical_adjustments,
            target_kcal=target_kcal,
            target_macros=macros,
            pa_level=pa_level,
        )
        row.save(update_fields={"note"})
        return _assessment_info(actor, row)

    return energy_formulas, set_energy


AssessmentService.energy_formulas, AssessmentService.set_energy = _energy_methods()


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


def _pregnancy_info(row: Any) -> PregnancyInfo:
    from django.utils import timezone

    from .calc.pregnancy import gain_target, gestational_age
    from .calc.registry import FormulaError

    days, trimester = None, ""
    if row.status == "active":
        try:
            age = gestational_age(
                on=timezone.localdate(),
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


def _clean_pregnancy(data: object) -> dict[str, Any]:
    from django.utils import timezone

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
            on=timezone.localdate(),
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

        values = _clean_pregnancy(data)
        key = common.key(idempotency_key)
        container, chart = policies.require_clinical_create(PregnancyFollowUp, actor=actor, chart_id=chart_id)
        sysid = common.deterministic_id("pregnancy", actor, key)
        existing = PregnancyFollowUp.objects.filter(pk=sysid).first()
        if existing is not None:
            return _pregnancy_info(existing)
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
        return _pregnancy_info(row)

    @service_method(read_only=True, since="0.1.0")
    def active(self, *, actor: Any, chart_id: UUID) -> PregnancyInfo | None:
        """The active pregnancy of the chart, or ``None``.

        Autorização: leitura do espaço **e** do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: nenhum.
        """
        from .models import PregnancyFollowUp

        policies.workspace(actor)
        row = (
            policies.clinical_queryset(PregnancyFollowUp, actor=actor, action="read", chart_id=chart_id)
            .filter(status=PregnancyFollowUp.Status.ACTIVE)
            .first()
        )
        return _pregnancy_info(row) if row is not None else None

    @service_method(read_only=False, since="0.1.0")
    def update(self, *, actor: Any, pregnancy_id: UUID, data: PregnancyInput, expected_revision: int) -> PregnancyInfo:
        """Correct the dating, the weight before pregnancy, the height or twins, with CAS.

        Autorização: alteração no espaço **e** no prontuário.
        Erros: NotFound; Forbidden; InvalidInput; Conflict("ended") ou Conflict("stale_revision").
        Efeitos: grava o que mudou.
        """
        from .models import PregnancyFollowUp

        values = _clean_pregnancy(data)
        row = policies.clinical_row(
            PregnancyFollowUp, actor=actor, row_id=pregnancy_id, field="pregnancy_id", write=True, lock=True
        )
        if row.status != PregnancyFollowUp.Status.ACTIVE:
            raise Conflict("ended")
        common.check_revision(row, expected_revision)
        common.apply_changes(row, values)
        return _pregnancy_info(row)

    @service_method(read_only=False, since="0.1.0")
    def end(self, *, actor: Any, pregnancy_id: UUID, ended_on: date, expected_revision: int) -> PregnancyInfo:
        """End the follow-up (birth or another ending), with CAS.

        Autorização: alteração no espaço **e** no prontuário.
        Erros: NotFound; Forbidden; InvalidInput para data futura; Conflict("ended") ou Conflict("stale_revision").
        Efeitos: grava a situação encerrada e a data.
        """
        from django.utils import timezone

        from .models import PregnancyFollowUp

        if not isinstance(ended_on, date) or ended_on > timezone.localdate():
            raise InvalidInput({"ended_on": [gettext("Informe uma data até hoje.")]})
        row = policies.clinical_row(
            PregnancyFollowUp, actor=actor, row_id=pregnancy_id, field="pregnancy_id", write=True, lock=True
        )
        if row.status != PregnancyFollowUp.Status.ACTIVE:
            raise Conflict("ended")
        common.check_revision(row, expected_revision)
        common.apply_changes(row, {"status": PregnancyFollowUp.Status.ENDED, "ended_on": ended_on})
        return _pregnancy_info(row)


def pregnancy_status(*, actor: Any, patient_id: UUID, on: date) -> str | None:
    """The trimester of the patient's active pregnancy on a date, for the lab results of the Core (``None`` otherwise)."""
    from applications.med_records.service_api import RecordsService

    from .calc.pregnancy import gestational_age
    from .calc.registry import FormulaError
    from .models import PregnancyFollowUp

    try:
        policies.workspace(actor)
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

        if kind not in SURVEY_KINDS:
            raise InvalidInput({"kind": [gettext("Escolha o tipo de inquérito.")]})
        if reference_date is not None and (
            not isinstance(reference_date, date) or reference_date > timezone.localdate()
        ):
            raise InvalidInput({"reference_date": [gettext("Use uma data que já passou.")]})
        if type(lactating) is not bool:
            raise InvalidInput({"lactating": [gettext("Informe sim ou não.")]})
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
        _days, months = age_of(patient.birth_date, now.date()) if patient.birth_date else (0, 0)
        sex = patient.sex if patient.sex in ("male", "female") else "unknown"
        stage = "pregnancy" if _active_pregnancy_id(actor, chart.sysid) is not None else ""
        if lactating:
            if sex != "female" or stage:
                raise InvalidInput({"lactating": [gettext("Só para paciente do sexo feminino, sem gestação ativa.")]})
            stage = "lactation"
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

        policies.workspace(actor)
        rows = policies.clinical_queryset(DietarySurvey, actor=actor, action="read", chart_id=chart_id)
        return tuple(_survey_header(row) for row in rows.order_by("-surveyed_at", "sysid")[:200])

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

        To change the food, remove the item and add another. A new measure is read from the food library.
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
            raise InvalidInput({"food_ref": [gettext("Para trocar o alimento, retire o item e inclua outro.")]})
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
