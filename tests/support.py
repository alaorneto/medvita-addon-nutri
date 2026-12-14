"""The shared clinic of the tests: organizations A and B with the Medvita Core apps and the nutrition team.

The core test kit has no public helper to create identities, memberships and groups outside
``build_service_scenario``. Like the Medvita Core's own ``tests/support.py``, this module uses the
same core provisioning functions the kit itself uses for the people and the organizations; every
container of the Core apps is created through their public services. It lives at the root of the
repository and never ships in a package; app code and app tests use only the ``clinic`` fixture.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

# Load order of the Medvita Core apps: a dependency comes first. Each epic of this repository adds
# its apps to NUTRI_APPS (and to tools/devenv.py and the CI) so the fixture opens and activates them.
CORE_APPS = ("med_patients", "med_scheduling", "med_records", "med_finance")
NUTRI_APPS: tuple[str, ...] = ("med_foods", "med_nutrition")
# The reference app of the harness (tests/apps), never published.
REFERENCE_APPS = ("nutri_reference",)
PASSWORD = "clinic-fixture-password"  # noqa: S105 - disposable identity of the test database
ROLES = ("admin", "reception", "doctor", "finance", "nutrologist", "nutritionist", "solo")
# The groups of the Medvita Core's access profiles, by key: the organization gets them when the apps
# are activated, and the fixture only puts the people in.
PROFILES = {
    "reception": "med_patients.reception",
    "professionals": "med_patients.health_professional",
    "physicians": "med_patients.physician",
    "finance": "med_finance.finance",
    "clinic_admins": "med_patients.clinic_admin",
}
GROUP_MEMBERS = {
    "reception": ("reception",),
    "professionals": ("doctor", "nutrologist", "nutritionist", "solo"),
    "physicians": ("doctor", "nutrologist"),
    "finance": ("finance",),
    "clinic_admins": ("admin",),
}
# The professional record of each clinical person: display name, council, number and state.
# (name, council, number, UF, region): the CRM goes by UF; the CRN by region, without UF (CRN-3 is SP's).
PROFESSIONALS = {
    "doctor": ("Dra. Ana", "crm", "123456", "SP", None),
    "nutrologist": ("Dr. Caio", "crm", "654321", "SP", None),
    "nutritionist": ("Nut. Bia", "crn", "12345", "", 3),
    "solo": ("Nut. Sol", "crn", "54321", "", 3),
}


@dataclass(frozen=True)
class Side:
    """One organization of the clinic: its people (by role), groups and containers (sysids)."""

    organization: Any
    admin: Any
    reception: Any
    doctor: Any
    finance: Any
    nutrologist: Any
    nutritionist: Any
    solo: Any
    groups: dict[str, UUID] = field(default_factory=dict)
    professionals: dict[str, UUID] = field(default_factory=dict)
    shared_archive: UUID | None = None
    solo_archive: UUID | None = None

    @property
    def pk(self) -> UUID:
        return self.organization.pk


@dataclass(frozen=True)
class Clinic:
    a: Side
    b: Side
    password: str = PASSWORD

    @property
    def org_a(self) -> Any:
        return self.a.organization

    @property
    def org_b(self) -> Any:
        return self.b.organization

    def side(self, organization: Any) -> Side:
        return self.a if organization.pk == self.a.pk else self.b

    @contextmanager
    def app_disabled(self, app_label: str, organization: Any | None = None):
        """Disable ``app_label`` (and the apps that depend on it) in ``organization``, A by default; enable after."""
        from skeleton.testing.service_api import _set_enabled, acting_as

        side = self.side(organization or self.org_a)
        with acting_as(side.admin, side.organization, source="test:clinic-disable"):
            _set_enabled(app_label, side.admin, enabled=False)
        try:
            yield
        finally:
            with acting_as(side.admin, side.organization, source="test:clinic-enable"):
                _set_enabled(app_label, side.admin, enabled=True)

    def shared_person(self, key: str, groups: tuple[str, ...]) -> Any:
        """A new person, member of A and of B, in the same profile groups of both (``groups`` by key).

        The core's slot kit (``assert_slot_contract``) asks for one person who sees a contribution in
        A and, with a subject of B, in B: the people of each side belong to one organization only.
        """
        from skeleton.access.models import AccessGroup
        from skeleton.access.services import add_group_member
        from skeleton.testing.people import add_member, make_person
        from skeleton.testing.service_api import acting_as

        person = make_person(email=f"{key}@both.example.test")
        for side in (self.a, self.b):
            membership = add_member(organization=side.organization, user=person)
            with acting_as(side.admin, side.organization, source="fixture:clinic-groups") as admin:
                for group_key in groups:
                    group = AccessGroup.objects.get(pk=side.groups[group_key])
                    add_group_member(user=admin, data={"group": group, "membership": membership})
        return person

    def caller(self, function: Any, user: Any, organization: Any | None = None):
        """A zero-argument call of ``function(actor)`` in the user's own context (for the kit's asserts)."""

        def call() -> Any:
            with self.as_user(user, organization) as actor:
                return function(actor)

        return call

    @contextmanager
    def as_user(self, user: Any, organization: Any | None = None):
        """Request and tenant context of ``user`` in ``organization`` (A by default); yields the actor."""
        from skeleton.testing.service_api import acting_as

        with acting_as(user, organization or self.org_a, source="test:clinic") as actor:
            yield actor

    def new_patient(self, side: Side, **values: Any) -> Any:
        """A patient registered by the reception of ``side`` through the patients' service."""
        from applications.med_patients.service_api import PatientInput, PatientService

        values.setdefault("full_name", "Paciente de Teste")
        with self.as_user(side.reception, side.organization) as actor:
            return PatientService().create(actor=actor, data=PatientInput(**values))

    def open_chart(self, side: Side, user: Any, patient_id: UUID, archive_id: UUID | None = None) -> Any:
        """The chart of the patient in the archive (the shared one by default), opened by ``user``."""
        from applications.med_records.service_api import RecordsService

        with self.as_user(user, side.organization) as actor:
            return RecordsService().open_chart(
                actor=actor, patient_id=patient_id, archive_id=archive_id or side.shared_archive
            )


def _identity(email: str) -> Any:
    from allauth.account.models import EmailAddress

    from skeleton.accounts.services import create_identity

    user = create_identity(email=email, password=PASSWORD)
    EmailAddress.objects.create(user=user, email=email, verified=True, primary=True)
    return user


def _set_up_core(admin: Any, people: dict[str, Any], groups: dict[str, UUID]) -> dict[str, Any]:
    """The containers of the Core apps, through their setup services, with the groups of the profiles."""
    from applications.med_patients.service_api import PatientService
    from applications.med_records.service_api import RecordsService
    from applications.med_scheduling.service_api import SchedulingService

    PatientService().setup(
        actor=admin,
        name="Pacientes",
        writer_group_ids=(groups["reception"], groups["professionals"]),
        reader_group_ids=(groups["finance"],),
        idempotency_key="patients",
    )
    scheduling = SchedulingService()
    scheduling.setup(
        actor=admin,
        practice_name="Consultório Central",
        reader_group_ids=tuple(groups.values()),
        manager_group_ids=(groups["reception"],),
        idempotency_key="practice",
    )
    professionals = {}
    for role, (name, council, number, state, region) in PROFESSIONALS.items():
        professionals[role] = scheduling.register_professional(
            actor=admin,
            display_name=name,
            council=council,
            council_number=number,
            council_state=state,
            council_region=region,
            membership_user_id=people[role].pk,
            idempotency_key=f"professional-{role}",
        ).sysid
    records = RecordsService()
    (shared,) = records.setup(actor=admin, member_group_ids=(groups["professionals"],), idempotency_key="records")
    solo = records.create_archive(
        actor=admin,
        name="Arquivo de Nut. Sol",
        kind="personal",
        owner_user_id=people["solo"].pk,
        writer_user_ids=(people["solo"].pk,),
        idempotency_key="solo-archive",
    )
    return {"professionals": professionals, "shared_archive": shared.sysid, "solo_archive": solo.sysid}


def _side(key: str, slug: str) -> Side:
    from skeleton.access.models import AccessGroup, Role
    from skeleton.access.profiles import reconcile_app_profiles
    from skeleton.access.services import add_group_member, provision_membership
    from skeleton.tenancy.context import system_context
    from skeleton.tenancy.models import Membership
    from skeleton.tenancy.services import create_organization
    from skeleton.testing.applications import activate_app
    from skeleton.testing.service_api import acting_as

    with system_context(reason="fixture:clinic-identities"):
        people = {role: _identity(f"{role}-{key}@{slug}.example.test") for role in ROLES}
    organization = create_organization(owner=people["admin"], slug=f"{slug}-{key}", name=f"Clínica {key.upper()}")
    with system_context(reason="fixture:clinic-members", organization_id=organization.pk):
        member = Role.objects.get(code="member")
        for role in ROLES[1:]:
            provision_membership(organization=organization, user=people[role], role=member)
    for label in CORE_APPS + NUTRI_APPS + REFERENCE_APPS:
        activate_app(label, organization.pk)
    # activate_app writes the installation directly; the reconciliation is what an activation by
    # the organization's administrator (or the catalog sync after migrate) runs in the same step.
    reconcile_app_profiles(organization_id=organization.pk)
    groups = {}
    with acting_as(people["admin"], organization, source="fixture:clinic-groups") as admin:
        for group_key, profile_id in PROFILES.items():
            group = AccessGroup.objects.get(profile_id=profile_id)
            for role in GROUP_MEMBERS[group_key]:
                membership = Membership.objects.get(user=people[role], is_active=True)
                add_group_member(user=admin, data={"group": group, "membership": membership})
            groups[group_key] = group.pk
        containers = _set_up_core(admin, people, groups)
    return Side(organization=organization, groups=groups, **people, **containers)


def build_clinic(slug: str = "clinic") -> Clinic:
    """Open the apps for every organization and build organizations A and B."""
    from skeleton.testing.applications import open_app

    for label in CORE_APPS + NUTRI_APPS + REFERENCE_APPS:
        open_app(label)
    return Clinic(a=_side("a", slug), b=_side("b", slug))
