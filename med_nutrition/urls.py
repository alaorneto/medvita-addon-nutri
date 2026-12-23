"""Pages of the clinical nutrition app (docs/spec.md, "Telas"): only sysids in the paths."""

from django.urls import path

from . import (
    assessment_views,
    energy_views,
    patient_views,
    periodization_views,
    photo_views,
    plan_views,
    prescription_views,
    survey_views,
    template_views,
    views,
)

app_name = "med_nutrition"
urlpatterns = [
    path("", views.home, name="home"),
    # The old addresses of the setup keep answering.
    path("setup/", views.setup_moved, name="setup"),
    path("screens/setup/", views.setup_screen, name="screen_setup"),
    # Configuração > Nutrição: the core guards the screens with apps.manage; the pages keep their own checks.
    path("settings/", views.settings_overview, name="settings"),
    path("settings/access/", views.settings_access, name="settings_access"),
    path("settings/scope/", views.settings_scope, name="settings_scope"),
    path("settings/validation/", views.settings_validation, name="settings_validation"),
    path("templates/create/", views.templates_create, name="templates_create"),
    path("patients/<uuid:patient_id>/", patient_views.patient_section, name="patient_section"),
    path("patients/<uuid:patient_id>/charts/<uuid:chart_id>/profile/", patient_views.profile, name="profile"),
    path("appointments/<uuid:appointment_id>/assess/", assessment_views.appointment_assess, name="appointment_assess"),
    path(
        "appointments/<uuid:appointment_id>/evolution/",
        assessment_views.appointment_evolution,
        name="appointment_evolution",
    ),
    path(
        "patients/<uuid:patient_id>/charts/<uuid:chart_id>/encounters/<uuid:encounter_id>/assess/",
        assessment_views.draft_assess,
        name="draft_assess",
    ),
    path("charts/<uuid:chart_id>/assessments/new/", assessment_views.assessment_new, name="assessment_new"),
    path("charts/<uuid:chart_id>/evolution/", assessment_views.evolution_chart, name="evolution_chart"),
    path("charts/<uuid:chart_id>/pregnancy/", energy_views.pregnancy, name="pregnancy"),
    path("charts/<uuid:chart_id>/pregnancy/end/", energy_views.pregnancy_end, name="pregnancy_end"),
    path("charts/<uuid:chart_id>/photos/", photo_views.photos, name="photos"),
    path("charts/<uuid:chart_id>/periodization/", periodization_views.periodizations, name="periodizations"),
    path("periodization/<uuid:periodization_id>/", periodization_views.periodization, name="periodization"),
    path(
        "periodization/<uuid:periodization_id>/active/",
        periodization_views.periodization_active,
        name="periodization_active",
    ),
    path(
        "periodization/<uuid:periodization_id>/phases/<uuid:phase_id>/remove/",
        periodization_views.phase_remove,
        name="phase_remove",
    ),
    path("charts/<uuid:chart_id>/photos/<uuid:photo_id>/withdraw/", photo_views.photo_withdraw, name="photo_withdraw"),
    path("charts/<uuid:chart_id>/surveys/new/", survey_views.survey_new, name="survey_new"),
    path("surveys/<uuid:survey_id>/", survey_views.survey_view, name="survey"),
    path("charts/<uuid:chart_id>/plans/new/", plan_views.plan_new, name="plan_new"),
    path(
        "patients/<uuid:patient_id>/charts/<uuid:chart_id>/plans/new/",
        plan_views.chart_plan_new,
        name="chart_plan_new",
    ),
    path("plans/<uuid:plan_id>/", plan_views.plan_view, name="plan"),
    path("plans/<uuid:plan_id>/edit/", plan_views.plan_edit, name="plan_edit"),
    path("plans/<uuid:plan_id>/finalize/", plan_views.plan_finalize, name="plan_finalize"),
    path("plans/<uuid:plan_id>/source/", plan_views.plan_source, name="plan_source"),
    path("plans/<uuid:plan_id>/command/", plan_views.plan_command, name="plan_command"),
    path("plans/<uuid:plan_id>/shopping/", plan_views.plan_shopping, name="plan_shopping"),
    path(
        "plans/<uuid:plan_id>/items/<uuid:item_id>/substitutes/",
        plan_views.plan_substitutes,
        name="plan_substitutes",
    ),
    path("plans/<uuid:plan_id>/items/<uuid:item_id>/swap/", plan_views.plan_swap, name="plan_swap"),
    path("plans/<uuid:plan_id>/deliver/", plan_views.plan_deliver, name="plan_deliver"),
    path("plans/<uuid:plan_id>/template/", plan_views.plan_template, name="plan_template"),
    path("plans/<uuid:plan_id>/archive/", plan_views.plan_archive, name="plan_archive"),
    path("plan-templates/", template_views.templates_list, name="templates"),
    path("products/", prescription_views.products, name="products"),
    path("products/<uuid:product_id>/toggle/", prescription_views.product_toggle, name="product_toggle"),
    path("charts/<uuid:chart_id>/prescriptions/new/", prescription_views.prescription_new, name="prescription_new"),
    path("prescriptions/<uuid:prescription_id>/", prescription_views.prescription_view, name="prescription"),
    path("prescriptions/<uuid:prescription_id>/edit/", prescription_views.prescription_edit, name="prescription_edit"),
    path(
        "prescriptions/<uuid:prescription_id>/template/",
        prescription_views.prescription_template,
        name="prescription_template",
    ),
    path(
        "prescriptions/<uuid:prescription_id>/command/",
        prescription_views.prescription_command,
        name="prescription_command",
    ),
    path("plan-templates/<uuid:template_id>/", template_views.template_edit, name="template_edit"),
    path("surveys/<uuid:survey_id>/edit/", survey_views.survey_edit, name="survey_edit"),
    path("surveys/<uuid:survey_id>/finalize/", survey_views.survey_finalize, name="survey_finalize"),
    path("assessments/<uuid:assessment_id>/energy/", energy_views.assessment_energy, name="assessment_energy"),
    path("assessments/<uuid:assessment_id>/", assessment_views.assessment_view, name="assessment"),
    path("assessments/<uuid:assessment_id>/edit/", assessment_views.assessment_edit, name="assessment_edit"),
    path(
        "assessments/<uuid:assessment_id>/bioimpedance/",
        assessment_views.assessment_bioimpedance,
        name="assessment_bioimpedance",
    ),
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
