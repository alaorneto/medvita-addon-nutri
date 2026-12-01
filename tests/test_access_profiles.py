"""The access profiles of the Nutri apps: groups created on activation, what a member reaches (#18).

It crosses the two apps and the core's group membership (not a public surface for apps), so it
lives at the root, like the Medvita Core's ``tests/test_access_profiles.py``.
"""

from __future__ import annotations

from applications.med_nutrition.tests.helpers import setup_workspace


def test_the_access_profiles_of_the_app(clinic, subtests):
    from skeleton.service_api.access import AccessService

    with clinic.as_user(clinic.a.admin) as admin:
        access = AccessService()
        groups = {
            profile: access.profile_group(actor=admin, profile_id=profile)
            for profile in ("med_nutrition.nutritionist", "med_nutrition.nutrologist")
        }
    with subtests.test("groups created on activation"):
        assert all(group is not None for group in groups.values())
        assert {group.name for group in groups.values()} == {"Nutricionista", "Nutrólogo"}
    with subtests.test("a person of the Nutricionista group uses the workspace and the food library"):
        from applications.med_foods.service_api import FoodService
        from applications.med_nutrition.service_api import NutritionService
        from skeleton.access.models import AccessGroup
        from skeleton.access.services import add_group_member
        from skeleton.tenancy.models import Membership

        setup_workspace(clinic, groups=())
        with clinic.as_user(clinic.a.admin) as admin:
            FoodService().setup(actor=admin, idempotency_key="library")
        with clinic.as_user(clinic.a.admin) as admin:
            workspace = NutritionService().workspace(actor=admin)
            library = FoodService().library(actor=admin)
            group = groups["med_nutrition.nutritionist"]
            for table, record in (
                ("med_nutrition.nutritionworkspace", workspace.sysid),
                ("med_foods.foodlibrary", library.sysid),
            ):
                for action in ("read", "update"):
                    access.grant_record_access(
                        actor=admin, table_key=table, record_id=record, action=action, group_id=group.sysid
                    )
            membership = Membership.objects.get(user=clinic.a.finance, is_active=True)
            add_group_member(
                user=admin, data={"group": AccessGroup.objects.get(pk=group.sysid), "membership": membership}
            )
        with clinic.as_user(clinic.a.finance) as actor:
            assert NutritionService().workspace(actor=actor).writable
            assert FoodService().library(actor=actor).writable
            # The profile says what the person reaches; without a CRN record it prescribes nothing.
            assert NutritionService().my_scope(actor=actor).empty
    with subtests.test("the reception gets nothing of the app"), clinic.as_user(clinic.a.reception) as actor:
        from applications.med_nutrition.service_api import NutritionService

        assert not NutritionService().can_configure_scope(actor=actor)
