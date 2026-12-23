"""The v6 design rules of the Nutri screens (#71), checked in the templates, the CSS and the manifests.

States and markers come from the core's vocabulary (``status_badge`` and ``marker`` over the domains
the app registers), never a badge written by hand; a button says what it does (verb and object); the
menu entries sit in the "Atendimento" group with an icon of their own; the charts keep the state tones
for states only. No database: the registries are filled by ``AppConfig.ready()``.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APPS = ("med_foods", "med_nutrition")
TEMPLATES = sorted(path for app in APPS for path in (ROOT / app / "templates").rglob("*.html"))
BARE_VERBS = {"Salvar", "Editar", "Finalizar", "Começar", "Incluir", "Escolher", "Buscar", "Confirmar"}
# Page and form buttons; a row button (``btn-sm``) names its row for screen readers instead.
BUTTON_LABEL = re.compile(r'class="btn btn-[a-z]+"[^>]*>(?:\{% include [^%]*%\})?\{% translate "([^"]+)" %\}')


def test_the_templates_exist():
    assert len(TEMPLATES) > 30


def test_no_badge_is_written_by_hand():
    for path in TEMPLATES:
        text = path.read_text(encoding="utf-8")
        assert 'class="badge' not in text, f"{path.relative_to(ROOT)}: use status_badge or marker"
    for app in APPS:
        for path in (ROOT / app).glob("*.py"):
            assert "badge-" not in path.read_text(encoding="utf-8"), (
                f"{path.relative_to(ROOT)}: tones live in vocabulary.py"
            )


def test_every_state_shown_has_its_tone():
    from applications.med_nutrition.calc import dri
    from applications.med_nutrition.models import Assessment, DietarySurvey, MealPlan, SupplementPrescription
    from skeleton.web.vocabulary import TONES, app_markers, app_states

    for domain, model in (
        ("med_nutrition.assessment", Assessment),
        ("med_nutrition.plan", MealPlan),
        ("med_nutrition.prescription", SupplementPrescription),
        ("med_nutrition.survey", DietarySurvey),
    ):
        states = app_states(domain)
        assert states is not None, domain
        assert set(model.Status.values) == set(states), domain
        assert states["draft"][1] == "neutral", domain
    assert set(app_states("med_nutrition.dri")) == set(dri.STATUS_LABELS)
    assert {tone for _label, tone in app_states("med_nutrition.dri").values()} <= TONES
    assert app_markers("med_nutrition.alert")["allergy_serious"][1] == "danger"
    assert app_markers("med_nutrition.scope")["outside"][1] == "danger"


def test_the_filters_draw_the_registered_tone():
    from skeleton.web.templatetags.skeleton_format import marker, status_badge

    assert 'badge-success badge-dot">Finalizado' in str(status_badge("final", "med_nutrition.plan"))
    assert 'badge-neutral badge-dot">Rascunho' in str(status_badge("draft", "med_nutrition.survey"))
    assert 'badge-danger badge-dot">' in str(status_badge("above_ul", "med_nutrition.dri"))
    assert str(marker("allergy", "med_nutrition.alert")) == '<span class="badge badge-warning">Alergia</span>'


def test_buttons_say_what_they_do():
    for path in TEMPLATES:
        for label in BUTTON_LABEL.findall(path.read_text(encoding="utf-8")):
            assert label not in BARE_VERBS, f"{path.relative_to(ROOT)}: button {label!r} needs its object"


def test_the_menu_entries_are_in_atendimento_with_their_own_icon():
    from skeleton.system.app_icons import icon_problems
    from skeleton.system.app_registry import all_apps

    entries = {manifest.app_label: manifest.navigation for manifest in all_apps() if manifest.app_label in APPS}
    assert set(entries) == set(APPS)
    for label, navigation in entries.items():
        assert navigation, label
        for entry in navigation:
            assert entry.subject == "Atendimento", label
            assert entry.icon_svg == "icons/menu.svg", label
    assert [problem for problem in icon_problems() if problem[0] in APPS] == []


def test_the_charts_keep_the_state_tones_for_states():
    css = (ROOT / "med_nutrition" / "static" / "med_nutrition" / "med_nutrition.css").read_text(encoding="utf-8")
    for tone in ("success", "warning", "danger"):
        assert f"--color-{tone}" not in css, tone
    assert "--color-fg-brand" in css


def test_no_time_element_inside_an_attribute():
    # `moment` writes <time>, whose quotes close the attribute it is in: an attribute takes the plain `date`.
    inside = re.compile(r"""\b(?:data-label|alt|title|aria-label|value|placeholder)="[^">]*\{\{[^}]*\|moment""")
    found = [path.name for path in TEMPLATES if inside.search(path.read_text(encoding="utf-8"))]
    assert not found, found


def test_every_date_input_has_the_value_the_browser_reads():
    # The browser empties an <input type="date"> with a localized value, and saving the form erases the date.
    found = [
        f"{path.name}:{number}"
        for app in APPS
        for path in (ROOT / app).glob("*.py")
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if "DateInput(" in line and 'format="%Y-%m-%d"' not in line
    ]
    assert not found, found
