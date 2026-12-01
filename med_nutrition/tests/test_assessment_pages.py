"""Pages of the assessment and the server-drawn charts."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from django.test import Client
from django.urls import reverse

from ..charts import growth_curves, line_chart
from ..service_api import AssessmentService
from .helpers import patient_with_chart, setup_workspace

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def test_line_chart_with_one_two_and_twenty_points():
    moments = [datetime(2026, 1, 1 + day % 28, tzinfo=UTC).replace(month=1 + day // 28) for day in range(20)]
    for count in (0, 1, 2, 20):
        svg = str(
            line_chart([(moment, Decimal(70 + index)) for index, moment in enumerate(moments[:count])], unit="kg")
        )
        assert svg.startswith("<svg") and 'role="img"' in svg
        assert "style=" not in svg and "<script" not in svg
        assert svg.count("<circle") == count and ("<polyline" in svg) == (count > 1)


def test_growth_curves_draw_five_z_lines_and_the_points():
    svg = str(growth_curves("bmi_for_age", sex="female", points=[(Decimal(1000), Decimal("15.5"), Decimal("0.1"))]))
    assert svg.count('class="mn-curve') == 5 and svg.count("<circle") == 1 and "style=" not in svg


def test_assessment_pages_by_role(clinic, subtests):
    setup_workspace(clinic)
    _patient, chart = patient_with_chart(clinic, birth_date=date(2022, 6, 1), sex="male")
    nutritionist = client_for(clinic.a.nutritionist)
    created = nutritionist.post(reverse("med_nutrition:assessment_new", args=(clinic.a.pk, chart.sysid)))
    assert created.status_code == 302
    assessment_id = created["Location"].rstrip("/").split("/")[-2]
    edit = reverse("med_nutrition:assessment_edit", args=(clinic.a.pk, assessment_id))
    page = nutritionist.get(edit)
    assert page.status_code == 200 and page["Cache-Control"].count("no-store") == 1
    revision = page.context["info"].header.revision
    saved = nutritionist.post(edit, {"revision": revision, "weight_kg": "14,2", "height_cm": "96"})
    assert saved.status_code == 302
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = AssessmentService().assessment(actor=actor, assessment_id=assessment_id)
    assert info.header.bmi is not None and info.growth
    refused = nutritionist.post(edit, {"revision": info.header.revision, "weight_kg": "900"})
    assert refused.status_code == 400 and "weight_kg" in refused.context["form"].errors
    finalize = reverse("med_nutrition:assessment_finalize", args=(clinic.a.pk, assessment_id))
    assert nutritionist.get(finalize).status_code == 200
    assert nutritionist.post(finalize, {"revision": info.header.revision}).status_code == 302
    view = reverse("med_nutrition:assessment", args=(clinic.a.pk, assessment_id))
    with subtests.test("read and print"):
        page = nutritionist.get(view)
        assert page.status_code == 200 and page.context["info"].sealed
        assert nutritionist.get(view + "?print=1").status_code == 200
        assert nutritionist.get(edit).status_code == 302  # a sealed assessment is not edited
    with subtests.test("charts"):
        evolution = nutritionist.get(reverse("med_nutrition:evolution_chart", args=(clinic.a.pk, chart.sysid)))
        assert evolution.status_code == 200 and b"<svg" in evolution.content
        curve = nutritionist.get(
            reverse("med_nutrition:growth_chart", args=(clinic.a.pk, assessment_id, "bmi_for_age"))
        )
        assert curve.status_code == 200 and b"mn-median" in curve.content
    with subtests.test("who does not read"):
        for user in (clinic.a.reception, clinic.a.finance):
            for address in (view, edit, finalize):
                assert client_for(user).get(address).status_code == 404


def test_templates_use_only_core_components():
    for path in sorted(TEMPLATES.rglob("*.html")):
        text = path.read_text(encoding="utf-8")
        assert "style=" not in text, path
        assert not re.search(r"\son[a-z]+=", text), path
        assert "|safe" not in text, path
        # Only the app's own static file, deferred: never an inline script.
        for tag in re.findall(r"<script[^>]*>", text):
            assert re.fullmatch(r"<script src=\"\{% static '[a-z_/]+\.js' %\}\" defer>", tag), (path, tag)
