"""The reference app of the Nutri tests: it uses the Medvita Core only through the service APIs."""

from __future__ import annotations

from django.apps import AppConfig


class NutriReferenceConfig(AppConfig):
    name = __package__
    label = "nutri_reference"
    verbose_name = "Referência do Nutri"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from pathlib import Path

        from skeleton.system.app_registry import AppManifest, register_app

        register_app(AppManifest.from_json(Path(self.path) / "manifest.json", app_config=self))
