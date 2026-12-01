"""Pages of the clinical nutrition app (docs/spec.md, "Telas"): only sysids in the paths."""

from django.urls import path

from . import assessment_views, energy_views, survey_views, views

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
    path("appointments/<uuid:appointment_id>/assess/", assessment_views.appointment_assess, name="appointment_assess"),
    path(
        "patients/<uuid:patient_id>/charts/<uuid:chart_id>/encounters/<uuid:encounter_id>/assess/",
        assessment_views.draft_assess,
        name="draft_assess",
    ),
    path("charts/<uuid:chart_id>/assessments/new/", assessment_views.assessment_new, name="assessment_new"),
    path("charts/<uuid:chart_id>/evolution/", assessment_views.evolution_chart, name="evolution_chart"),
    path("charts/<uuid:chart_id>/pregnancy/", energy_views.pregnancy, name="pregnancy"),
    path("charts/<uuid:chart_id>/surveys/new/", survey_views.survey_new, name="survey_new"),
    path("surveys/<uuid:survey_id>/", survey_views.survey_view, name="survey"),
    path("surveys/<uuid:survey_id>/edit/", survey_views.survey_edit, name="survey_edit"),
    path("surveys/<uuid:survey_id>/finalize/", survey_views.survey_finalize, name="survey_finalize"),
    path("assessments/<uuid:assessment_id>/energy/", energy_views.assessment_energy, name="assessment_energy"),
    path("assessments/<uuid:assessment_id>/", assessment_views.assessment_view, name="assessment"),
    path("assessments/<uuid:assessment_id>/edit/", assessment_views.assessment_edit, name="assessment_edit"),
    path(
        "assessments/<uuid:assessment_id>/finalize/", assessment_views.assessment_finalize, name="assessment_finalize"
    ),
    path(
        "assessments/<uuid:assessment_id>/supersede/",
        assessment_views.assessment_supersede,
        name="assessment_supersede",
    ),
    path(
        "assessments/<uuid:assessment_id>/growth/<slug:indicator>/", assessment_views.growth_chart, name="growth_chart"
    ),
]
