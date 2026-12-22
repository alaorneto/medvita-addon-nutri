"""The reference app of the Nutri tests: it uses the Medvita Core only through the service APIs."""

from __future__ import annotations

from django.apps import AppConfig

# The patients each external person of a test acts for, by the ``sysid`` of the access: it stands for the portal's
# app of the medvita-business, which is not installed here (``register_portal_patients``).
PORTAL_LINKS: dict = {}


def _portal_patients(*, actor, access_id):
    return PORTAL_LINKS.get(access_id, ())


class NutriReferenceConfig(AppConfig):
    name = __package__
    label = "nutri_reference"
    verbose_name = "Referência do Nutri"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from pathlib import Path

        from skeleton.system.app_registry import AppManifest, register_app

        register_app(AppManifest.from_json(Path(self.path) / "manifest.json", app_config=self))
        from applications.med_patients.service_api import register_portal_patients

        register_portal_patients("nutri_reference.portal", _portal_patients)
