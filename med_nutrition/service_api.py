"""Service API of the clinical nutrition app: the only module other apps may import (docs/service-api.md).

Every clinical method goes through ``policies.py``: the workspace **and** the patient's chart, read
by the records service. A chart the actor does not read answers ``NotFound``; one the actor only
reads answers ``Forbidden("chart_read_only")`` on writes.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from django.utils.translation import gettext

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound, ServiceAPI, service_method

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
    "CouncilScope",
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
