"""Photographs of evolution by pose (RF-13, #93): the file is an attachment of the chart in the Core and only its
reference, the pose and the date are kept here; the comparison by pose, the trail and the denials."""

from __future__ import annotations

import io
from datetime import date, timedelta
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from applications.med_records.service_api import RecordsService
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.testing.service_api import assert_service_contract

from ..service_api import AssessmentService, PhotoService
from .helpers import admin_trail, clinic_day, patient_with_chart, png_bytes, setup_workspace


def service():
    return PhotoService()


@pytest.fixture
def photo_chart(clinic):
    setup_workspace(clinic)
    setup_workspace(clinic, clinic.b)
    _patient, chart = patient_with_chart(clinic, birth_date=date(1990, 6, 1), sex="female")
    return clinic, chart


def _add(actor, chart, pose="front", days_ago=0, **values):
    return service().add_photo(
        actor=actor,
        chart_id=chart.sysid,
        pose=pose,
        taken_on=clinic_day() - timedelta(days=days_ago),
        stream=io.BytesIO(png_bytes()),
        idempotency_key=values.pop("idempotency_key", uuid4().hex),
        **values,
    )


def test_service_contract():
    assert_service_contract(PhotoService)


def test_rf13_the_photo_is_an_attachment_of_the_chart(photo_chart):
    clinic, chart = photo_chart
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assessment = AssessmentService().start(actor=actor, chart_id=chart.sysid, idempotency_key="a1")
        first = _add(actor, chart, days_ago=60, note="Início", idempotency_key="p1")
        assert _add(actor, chart, days_ago=60, idempotency_key="p1") == first  # the same key: no second file
        second = _add(actor, chart, assessment_id=assessment.header.sysid)
        _add(actor, chart, pose="side")
        attachments = RecordsService().attachments(actor=actor, chart_id=chart.sysid)
        # Only the reference is here; the file is the Core's, with a name made here (no personal datum).
        assert {item.sysid for item in attachments} == {
            photo.attachment_id for photo in service().photos(actor=actor, chart_id=chart.sysid)
        }
        assert {item.filename for item in attachments} == {"evolucao-front.png", "evolucao-side.png"}
        assert {item.content_type for item in attachments} == {"image/png"}
        photos = service().photos(actor=actor, chart_id=chart.sysid)
        assert [photo.taken_on for photo in photos][-1] == first.taken_on and second.assessment_id
        url = service().photo_url(actor=actor, photo_id=first.sysid)
        withdrawn = service().withdraw_photo(actor=actor, photo_id=first.sysid, expected_revision=first.revision)
        assert not withdrawn.is_active
        assert first.sysid not in {photo.sysid for photo in service().photos(actor=actor, chart_id=chart.sysid)}
        assert len(RecordsService().attachments(actor=actor, chart_id=chart.sysid)) == 3  # nothing deleted
        with pytest.raises(Conflict):
            service().withdraw_photo(actor=actor, photo_id=second.sysid, expected_revision=99)
    client = Client()
    client.force_login(clinic.a.nutritionist)
    assert client.get(url).status_code == 200
    rows = admin_trail(clinic, chart.sysid, page_size=100)
    assert ("page_med_nutrition_photos", "med_nutrition.evolutionphoto") in {(r.via, r.target_table) for r in rows}


@pytest.mark.parametrize(
    ("values", "field"),
    [
        ({"pose": "top"}, "pose"),
        ({"taken_on": clinic_day() + timedelta(days=2)}, "taken_on"),
        ({"note": "x" * 201}, "note"),
        ({"stream": io.BytesIO(b"GIF89a fake")}, "file"),
        ({"stream": io.BytesIO(b"%PDF-1.4 not a photo")}, "file"),
    ],
)
def test_rf13_invalid_photo_names_the_field(photo_chart, values, field):
    clinic, chart = photo_chart
    data = {
        "chart_id": chart.sysid,
        "pose": "front",
        "taken_on": clinic_day(),
        "stream": io.BytesIO(png_bytes()),
        "idempotency_key": "bad",
        **values,
    }
    with clinic.as_user(clinic.a.nutritionist) as actor:
        with pytest.raises(InvalidInput) as refused:
            service().add_photo(actor=actor, **data)
        assert field in refused.value.errors
        assert RecordsService().attachments(actor=actor, chart_id=chart.sysid) == ()


def test_rf13_an_assessment_of_another_chart_is_refused(photo_chart):
    clinic, chart = photo_chart
    _other_patient, other = patient_with_chart(clinic, birth_date=date(1980, 1, 1), sex="male")
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assessment = AssessmentService().start(actor=actor, chart_id=other.sysid, idempotency_key="a2")
        with pytest.raises(InvalidInput) as refused:
            _add(actor, chart, assessment_id=assessment.header.sysid)
    assert "assessment_id" in refused.value.errors


def test_rf13_reception_and_organization_b_get_not_found(photo_chart):
    clinic, chart = photo_chart
    with clinic.as_user(clinic.a.nutritionist) as actor:
        photo = _add(actor, chart)
    with clinic.as_user(clinic.a.reception) as actor:
        with pytest.raises(NotFound):
            service().photo_url(actor=actor, photo_id=photo.sysid)
        with pytest.raises(NotFound):
            service().photos(actor=actor, chart_id=chart.sysid)
        with pytest.raises((NotFound, Forbidden)):
            _add(actor, chart)
    with clinic.as_user(clinic.b.nutritionist, clinic.org_b) as actor:
        for call in (
            lambda: service().photo_url(actor=actor, photo_id=photo.sysid),
            lambda: service().photos(actor=actor, chart_id=chart.sysid),
            lambda: service().withdraw_photo(actor=actor, photo_id=photo.sysid, expected_revision=photo.revision),
            lambda: _add(actor, chart),
        ):
            with pytest.raises(NotFound):
                call()


def test_rf13_the_page_sends_and_compares_by_pose(photo_chart):
    clinic, chart = photo_chart
    with clinic.as_user(clinic.a.nutritionist) as actor:
        old = _add(actor, chart, days_ago=90)
        _add(actor, chart, pose="back", days_ago=30)
    address = reverse("med_nutrition:photos", args=(clinic.a.pk, chart.sysid))
    client = Client()
    client.force_login(clinic.a.nutritionist)
    sent = client.post(
        address,
        {
            "taken_on": clinic_day().isoformat(),
            "note": "",
            "side": SimpleUploadedFile("Maria Silva perfil.png", png_bytes(), content_type="image/png"),
            "front": SimpleUploadedFile("Maria Silva frente.png", png_bytes(), content_type="image/png"),
        },
    )
    assert sent.status_code == 302 and sent["Location"].endswith("?pose=front")
    page = client.get(address, {"pose": "front"})
    assert page.status_code == 200
    shown = page.context["shown"]
    assert [item["photo"].sysid for item in shown][0] == old.sysid and len(shown) == 2
    assert all(item["url"] for item in shown)
    body = page.content.decode()
    assert "Maria" not in body and body.count("<img ") == 2
    refused = client.post(
        address,
        {
            "taken_on": clinic_day().isoformat(),
            "front": SimpleUploadedFile("ok.png", png_bytes(), content_type="image/png"),
            "back": SimpleUploadedFile("x.png", b"not an image", content_type="image/png"),
        },
    )
    assert refused.status_code == 400 and "back" in refused.context["form"].errors
    empty = client.post(address, {"taken_on": clinic_day().isoformat()})
    assert empty.status_code == 400 and "ao menos uma pose" in empty.content.decode()
    # All the poses of a submission or none: the valid front of the refused one is not there.
    listed = client.get(address, {"pose": "side"})
    assert len(listed.context["shown"]) == 1
    assert [len(day["poses"]) for day in listed.context["days"]] == [2, 1, 1]
    client.force_login(clinic.a.reception)
    assert client.get(address).status_code == 404
