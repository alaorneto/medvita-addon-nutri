"""The canonical CSV of bioimpedance (RF-12, #94; ADR-006): the reader and its ranges, the import into a draft,
the report by line and column, and the refusals."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from ..calc.bioimpedance import BioimpedanceFileError, pick, read
from ..service_api import AssessmentService
from .helpers import patient_with_chart, setup_workspace

TODAY = date(2026, 12, 15)


def service():
    return AssessmentService()


def test_rf12_the_reader_with_ranges_and_derived_masses():
    content = (
        "data;peso_kg;gordura_pct;massa_gorda_kg;agua_pct;gordura_visceral;aparelho\n"
        "2026-12-10;80,0;25,4;;55,1;9;Balança X 200\n"
        "2026-12-14;80;99;;;;X\n"  # fat out of range
        "2026-12-14;80;20;90;;;X\n"  # fat mass above the weight
        "14/12/2026;80;20;;;;X\n"  # not ISO
        "2026-12-20;80;20;;;;X\n"  # future
        "2026-12-13;;21;;;;\n"  # no weight: nothing derived
        "2026-12-12;80;abc;;;;X\n"
        "2026-12-12;80\n"
        "\n"
    ).encode()
    parsed = read(content, today=TODAY)
    first, second = parsed.measurements
    assert (first.line, first.fat_percent, first.fat_mass_kg, first.lean_mass_kg) == (
        2,
        Decimal("25.4"),
        Decimal("20.3"),
        Decimal("59.7"),
    )
    assert first.derived == ("massa_gorda_kg", "massa_magra_kg") and first.device == "Balança X 200"
    assert (second.weight_kg, second.fat_mass_kg, second.lean_mass_kg, second.derived) == (None, None, None, ())
    assert [(item.line, item.column, item.reason) for item in parsed.refused] == [
        (3, "gordura_pct", "out_of_range"),
        (4, "massa_gorda_kg", "inconsistent"),
        (5, "data", "not_a_date"),
        (6, "data", "future"),
        (8, "gordura_pct", "not_a_number"),
        (9, "", "columns"),
    ]
    assert pick(parsed.measurements, assessed_on=TODAY).line == 7
    assert pick(parsed.measurements, assessed_on=TODAY + timedelta(days=30)) is None
    comma = read(b"data,gordura_pct\n2026-12-01,18.5\n", today=TODAY)
    assert comma.measurements[0].fat_percent == Decimal("18.5")


@pytest.mark.parametrize(
    ("content", "code", "column"),
    [
        (b"", "empty", ""),
        (b"data;peso_kg\n2026-12-01;80\n", "missing_column", "gordura_pct"),
        (b"data;gordura_pct;peso\n", "unknown_column", "peso"),
        (b"data;data;gordura_pct\n", "header", ""),
        (b"\xff\xfedata", "encoding", ""),
        (b"data;gordura_pct\n" + b"2026-12-01;20\n" * 501, "too_many_lines", ""),
        (b"x" * (256 * 1024 + 1), "too_large", ""),
    ],
)
def test_rf12_a_file_refused_whole(content, code, column):
    with pytest.raises(BioimpedanceFileError) as refused:
        read(content, today=TODAY)
    assert (refused.value.code, refused.value.column) == (code, column)


@pytest.fixture
def draft(clinic):
    setup_workspace(clinic)
    setup_workspace(clinic, clinic.b)
    _patient, chart = patient_with_chart(clinic, birth_date=date(1990, 3, 10), sex="male")
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = service().start(actor=actor, chart_id=chart.sysid, idempotency_key="a1")
        info = service().set_measures(
            actor=actor,
            assessment_id=info.header.sysid,
            measures=(
                ("weight_kg", Decimal("80")),
                ("height_cm", Decimal("175")),
                ("skinfold_chest_mm", Decimal("12")),
                ("skinfold_abdominal_mm", Decimal("25")),
                ("skinfold_thigh_mm", Decimal("18")),
            ),
            expected_revision=info.header.revision,
        )
    return clinic, chart, info


def _csv(*lines):
    today = timezone.localdate()
    body = [
        line.replace("{d0}", today.isoformat()).replace("{d3}", (today - timedelta(days=3)).isoformat())
        for line in lines
    ]
    return ("data;peso_kg;gordura_pct;aparelho\n" + "\n".join(body) + "\n").encode()


def test_rf12_import_into_the_draft_and_keep_it_on_recompute(draft):
    clinic, _chart, info = draft
    with clinic.as_user(clinic.a.nutritionist) as actor:
        result = service().import_bioimpedance(
            actor=actor,
            assessment_id=info.header.sysid,
            content=_csv("{d3};80;24;Aparelho A", "{d0};79,5;23,5;Aparelho A", "{d0};80;101;Aparelho A"),
            expected_revision=info.header.revision,
        )
        assert result.used_line == 3 and result.valid_lines == 2
        assert [(item.line, item.column, item.reason) for item in result.refused] == [
            (4, "gordura_pct", "out_of_range")
        ]
        (bia,) = result.info.compositions
        assert (bia.source, bia.protocol_code, bia.fat_percent, bia.device) == (
            "bioimpedance",
            "bia",
            Decimal("23.5"),
            "Aparelho A",
        )
        assert bia.measured_on == timezone.localdate() and bia.fat_mass_kg == Decimal("18.7")
        assert dict(result.info.measures)["weight_kg"] == Decimal("80")  # the measures of the assessment stay
        # Computing a skinfold protocol keeps the imported bioimpedance.
        computed = service().compute(
            actor=actor,
            assessment_id=info.header.sysid,
            protocols=("bodycomp.jp3_male",),
            expected_revision=result.info.header.revision,
        )
        assert {item.source for item in computed.compositions} == {"bioimpedance", "calculated"}
        # A second import replaces the first; a stale revision loses.
        again = service().import_bioimpedance(
            actor=actor,
            assessment_id=info.header.sysid,
            content=_csv("{d0};80;22;B"),
            expected_revision=computed.header.revision,
        )
        assert [item.fat_percent for item in again.info.compositions if item.source == "bioimpedance"] == [
            Decimal("22.0")
        ]
        with pytest.raises(Conflict):
            service().import_bioimpedance(
                actor=actor, assessment_id=info.header.sysid, content=_csv("{d0};80;22;B"), expected_revision=1
            )
        # Out of the window: nothing written.
        old = service().import_bioimpedance(
            actor=actor,
            assessment_id=info.header.sysid,
            content=b"data;gordura_pct\n2020-01-01;20\n",
            expected_revision=again.info.header.revision,
        )
        assert old.used_line is None and old.info.header.revision == again.info.header.revision
        with pytest.raises(InvalidInput) as whole:
            service().import_bioimpedance(
                actor=actor,
                assessment_id=info.header.sysid,
                content=b"data;peso_kg\n",
                expected_revision=again.info.header.revision,
            )
        assert "file" in whole.value.errors
        final = service().finalize(
            actor=actor, assessment_id=info.header.sysid, expected_revision=again.info.header.revision
        )
        with pytest.raises(Conflict) as sealed:
            service().import_bioimpedance(
                actor=actor,
                assessment_id=info.header.sysid,
                content=_csv("{d0};80;22;B"),
                expected_revision=final.assessment.header.revision,
            )
        assert sealed.value.code == "final"


def test_rf12_only_the_author_and_never_organization_b(draft):
    clinic, _chart, info = draft
    for user, organization, error in (
        (clinic.a.doctor, None, Forbidden),
        (clinic.a.reception, None, NotFound),
        (clinic.b.nutritionist, clinic.org_b, NotFound),
    ):
        with clinic.as_user(user, organization) as actor, pytest.raises(error):
            service().import_bioimpedance(
                actor=actor,
                assessment_id=info.header.sysid,
                content=_csv("{d0};80;22;B"),
                expected_revision=info.header.revision,
            )


def test_rf12_the_page_imports_and_reports_by_line(draft):
    clinic, _chart, info = draft
    address = reverse("med_nutrition:assessment_bioimpedance", args=(clinic.a.pk, info.header.sysid))
    client = Client()
    client.force_login(clinic.a.nutritionist)
    assert client.get(address).status_code == 200
    page = client.post(
        address,
        {
            "revision": info.header.revision,
            "file": SimpleUploadedFile("exportacao.csv", _csv("{d0};80;23;A", "{d0};80;x;A"), content_type="text/csv"),
        },
    )
    assert page.status_code == 200 and page.context["report"].used_line == 2
    body = page.content.decode()
    assert page.context["refusals"] == [{"line": 3, "column": "gordura_pct", "reason": "não é número"}]
    assert "gordura_pct" in body and "Bioimpedância importada da linha 2." in body
    refused = client.post(
        address,
        {"revision": page.context["info"].header.revision, "file": SimpleUploadedFile("x.csv", b"a;b\n", "text/csv")},
    )
    assert refused.status_code == 400 and "Coluna desconhecida" in refused.content.decode()
    client.force_login(clinic.a.reception)
    assert client.get(address).status_code == 404
