from django.apps import AppConfig
from django.utils.translation import gettext_lazy


class MedNutritionConfig(AppConfig):
    name = __package__
    label = "med_nutrition"
    verbose_name = gettext_lazy("Nutrição clínica")
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from pathlib import Path

        from skeleton.system.app_registry import AppManifest, register_app

        register_app(AppManifest.from_json(Path(self.path) / "manifest.json", app_config=self))
        from . import integration, registration, sections, slots, vocabulary

        registration.register_tables()
        registration.register_assessments()
        registration.register_energy_and_pregnancy()
        registration.register_surveys()
        registration.register_plans()
        registration.register_prescriptions()
        registration.register_photos()
        registration.register_periodization()
        sections.register()
        integration.register()
        registration.register_library_tabs()
        slots.declare_slots()
        slots.contribute_all()
        vocabulary.register()
