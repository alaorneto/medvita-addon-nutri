"""The only access path of the clinical nutrition app (AGENTS.md of the root, "Acesso em conjunção").

A clinical row needs **both**: the action on the app's container (``NutritionWorkspace``, through the
core's ``authorized_queryset``/``require_parent_action``) and the chart of that patient readable
(or writable) through the records service. The second only restricts: if either side denies, the
answer is to deny. No other module of the app calls ``authorized_queryset``: a test parses every
module with ``ast`` and fails otherwise.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.utils.translation import gettext

from skeleton.service_api import Forbidden, NotFound, as_uuid, request_memo

from .models import NutritionWorkspace


def workspace(actor: Any, *, write: bool = False) -> NutritionWorkspace:
    """The default workspace; ``NotFound`` when unreadable or not set up, ``Forbidden`` when only readable."""
    from skeleton.access.policies import authorized_queryset

    if write:
        found = authorized_queryset(NutritionWorkspace, user=actor, action="update").filter(is_default=True).first()
        if found is not None:
            return found
    found = authorized_queryset(NutritionWorkspace, user=actor, action="read").filter(is_default=True).first()
    if found is None:
        raise NotFound()
    if write:
        raise Forbidden()
    return found


def require_workspace(actor: Any) -> UUID:
    """The read side of the workspace for a method that only checks it: ``NotFound`` when unreadable.

    Answered once per request (``request_memo``): the patient pages ask it from every contribution."""
    return request_memo("med_nutrition.workspace", "read", lambda: workspace(actor).sysid)


def workspace_writable(actor: Any, row: NutritionWorkspace) -> bool:
    def load() -> bool:
        from skeleton.access.policies import authorized_queryset

        return authorized_queryset(NutritionWorkspace, user=actor, action="update").filter(pk=row.pk).exists()

    return request_memo("med_nutrition.workspace_writable", row.pk, load)


def clinical_chart(*, actor: Any, chart_id: object, write: bool = False) -> Any:
    """The chart read by the records service.

    ``NotFound`` when the actor does not read it (or it is of another organization);
    ``Forbidden("chart_read_only")`` when ``write`` and the actor only reads it.
    """
    from applications.med_records.service_api import RecordsService

    pk = as_uuid(chart_id, field="chart_id")
    chart = request_memo("med_nutrition.chart", pk, lambda: RecordsService().chart(actor=actor, chart_id=pk))
    if write and not chart.writable:
        raise Forbidden(gettext("Você só lê este prontuário."), code="chart_read_only")
    return chart


def readable_archive_ids(actor: Any) -> list[UUID]:
    """The clinical archives the actor reads, by the records service (the "which patients" side)."""
    from applications.med_records.service_api import RecordsService

    return [item.sysid for item in RecordsService().archives(actor=actor)]


def patient_charts(*, actor: Any, patient_id: object) -> tuple[Any, ...]:
    """The patient's charts the actor reads, by the records service (empty for a patient of another
    organization, one the actor reads in no archive or one that does not exist)."""
    from applications.med_records.service_api import RecordsService

    pk = as_uuid(patient_id, field="patient_id")

    def load() -> tuple[Any, ...]:
        charts = RecordsService().charts_for_patient(actor=actor, patient_id=pk)
        # Each one is the chart that ``clinical_chart`` reads (the same ChartInfo, built by the same rule):
        # kept for the request, the profile and the lists of the patient's tab do not ask for it again.
        for chart in charts:
            request_memo("med_nutrition.chart", chart.sysid, lambda chart=chart: chart)
        return charts

    return request_memo("med_nutrition.patient_charts", pk, load)


def charts_queryset(model: type, *, actor: Any, charts: tuple[Any, ...]) -> Any:
    """Rows of a clinical table the actor reads in ``charts``, charts read by ``patient_charts``: the
    workspace side here, the chart side already answered by the records service, in one query for all of them."""
    from skeleton.access.policies import authorized_queryset

    try:
        rows = authorized_queryset(model, user=actor, action="read")
    except PermissionDenied:
        return model.objects.none()
    return rows.filter(chart_id__in=[chart.sysid for chart in charts])


def clinical_queryset(model: type, *, actor: Any, action: str, chart_id: object | None = None) -> Any:
    """Rows of a clinical table the actor may ``action``: authorized on the workspace **and** in a readable chart.

    With ``chart_id``, only that chart's rows (``NotFound`` if the chart is unreadable); without it,
    the rows of every archive the actor reads. An actor without the table permission gets an empty
    queryset, never an error, so a list answers like "nothing".
    """
    from skeleton.access.policies import authorized_queryset

    try:
        rows = authorized_queryset(model, user=actor, action=action)
    except PermissionDenied:
        return model.objects.none()
    if chart_id is not None:
        chart = clinical_chart(actor=actor, chart_id=chart_id, write=action != "read")
        return rows.filter(chart_id=chart.sysid)
    return rows.filter(archive_id__in=readable_archive_ids(actor))


def clinical_row(
    model: type, *, actor: Any, row_id: object, field: str, write: bool = False, lock: bool = False
) -> Any:
    """One clinical row by ``sysid``: ``NotFound`` when either side denies reading; ``Forbidden`` when
    the actor reads it but may not write (the workspace or the chart is read-only)."""
    pk = as_uuid(row_id, field=field)
    if write:
        # The update side first (it also needs the chart readable); only a refusal asks the read side, to
        # tell "not found" from "read only". One pass of the conjunction on the common path (RNF-12).
        writable = clinical_queryset(model, actor=actor, action="update").filter(pk=pk)
        if lock:
            writable = writable.select_for_update()
        found = writable.first()
        if found is None:
            if clinical_queryset(model, actor=actor, action="read").filter(pk=pk).exists():
                raise Forbidden()
            raise NotFound()
        clinical_chart(actor=actor, chart_id=found.chart_id, write=True)
        return found
    row = clinical_queryset(model, actor=actor, action="read").filter(pk=pk).first()
    if row is None:
        raise NotFound()
    return row


def require_clinical_create(model: type, *, actor: Any, chart_id: object) -> tuple[NutritionWorkspace, Any]:
    """The workspace (``create`` on the child table) **and** the writable chart, or the refusal of either side."""
    from skeleton.access.policies import require_parent_action

    chart = clinical_chart(actor=actor, chart_id=chart_id, write=True)
    container = workspace(actor, write=True)
    try:
        require_parent_action(model, container, user=actor, action="create")
    except PermissionDenied:
        raise Forbidden() from None
    return container, chart


def workspace_queryset(model: type, *, actor: Any, action: str) -> Any:
    """Rows of a non-clinical table of the workspace (the scope selection, templates, products)."""
    from skeleton.access.policies import authorized_queryset

    try:
        return authorized_queryset(model, user=actor, action=action)
    except PermissionDenied:
        return model.objects.none()


def require_workspace_create(model: type, *, actor: Any) -> NutritionWorkspace:
    from skeleton.access.policies import require_parent_action

    container = workspace(actor, write=True)
    try:
        require_parent_action(model, container, user=actor, action="create")
    except PermissionDenied:
        raise Forbidden() from None
    return container


def child_value(model: type, *, actor: Any, field: str, column: str, order: str = "sysid", **filters: Any) -> Any:
    """A column of the readable row of a derived table that belongs to each outer clinical row, as a
    ``Subquery`` over ``OuterRef("pk")``: the outer rows are already authorized by the conjunction, and
    the derived table is read through ``authorized_queryset`` as in ``child_queryset``, in the same query.
    With several rows, the first by ``order``."""
    from django.db.models import OuterRef, Subquery

    from skeleton.access.policies import authorized_queryset

    try:
        rows = authorized_queryset(model, user=actor, action="read")
    except PermissionDenied:
        rows = model.objects.none()
    return Subquery(rows.filter(**{field: OuterRef("pk")}, **filters).order_by(order).values(column)[:1])


def child_queryset(model: type, *, actor: Any, action: str, field: str, parents: Any) -> Any:
    """Rows of a table derived from a clinical row (the measures of an assessment...) whose ``field`` is in
    ``parents``, parents already authorized by the conjunction; the core checks the derivation again."""
    from skeleton.access.policies import authorized_queryset

    try:
        rows = authorized_queryset(model, user=actor, action=action)
    except PermissionDenied:
        return model.objects.none()
    return rows.filter(**{f"{field}__in": parents})
