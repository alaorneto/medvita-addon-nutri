"""Pages of the clinical nutrition app (docs/spec.md, "Telas"): only sysids in the paths."""

from django.urls import path

from . import views

app_name = "med_nutrition"
urlpatterns = [
    path("", views.home, name="home"),
    path("setup/", views.setup_view, name="setup"),
    # The cards of Configurações → Apps: the core guards them with apps.manage; the pages keep their own checks.
    path("screens/setup/", views.setup_screen, name="screen_setup"),
    path("settings/scope/", views.settings_scope, name="settings_scope"),
    path("templates/create/", views.templates_create, name="templates_create"),
    path("patients/<uuid:patient_id>/", views.patient_section, name="patient_section"),
    path("patients/<uuid:patient_id>/charts/<uuid:chart_id>/profile/", views.profile_save, name="profile_save"),
    path("appointments/<uuid:appointment_id>/assess/", views.appointment_assess, name="appointment_assess"),
    path(
        "patients/<uuid:patient_id>/charts/<uuid:chart_id>/encounters/<uuid:encounter_id>/assess/",
        views.draft_assess,
        name="draft_assess",
    ),
]
