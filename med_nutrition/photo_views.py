"""Photographs of evolution by pose (RF-13, #93): send, compare two dates of a pose side by side, withdraw.

The file is an attachment of the chart in the Core; the page asks its address only for the two photographs
it shows, so each one shown goes to the chart's trail. The address carries only ``sysid`` and the pose.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID, uuid4

from django import forms
from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext, ngettext
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from applications.med_patients.service_api import clinic_page, clinic_today
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from . import comparison
from .clinical_page import chart_writable, frame
from .service_api import PHOTO_POSES, AssessmentService, PhotoService

POSE_LABELS = {"front": _("Frente"), "side": _("Perfil"), "back": _("Costas")}


class PhotoForm(forms.Form):
    """The photographs of one day: the poses that were taken, in one submission."""

    taken_on = forms.DateField(
        label=_("Data da foto"), widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
    )
    note = forms.CharField(label=_("Observação"), max_length=200, required=False)
    front = forms.FileField(label=_("Frente"), required=False)
    side = forms.FileField(label=_("Perfil"), required=False)
    back = forms.FileField(label=_("Costas"), required=False)

    sections = (("", (("taken_on", 4), ("note", 8), ("front", 4), ("side", 4), ("back", 4))),)

    def __init__(self, *args: Any, today: date, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for pose in PHOTO_POSES:
            self.fields[pose].widget.attrs["accept"] = "image/jpeg,image/png"
        self.fields["taken_on"].widget.attrs["max"] = today.isoformat()
        self.initial.setdefault("taken_on", today)

    def clean(self) -> dict[str, Any]:
        values = super().clean() or {}
        if not self.errors and not any(values.get(pose) for pose in PHOTO_POSES):
            raise forms.ValidationError(_("Escolha a foto de ao menos uma pose."))
        return values


def _pick(photos: list[Any], wanted: str) -> Any:
    for photo in photos:
        if str(photo.sysid) == wanted:
            return photo
    return None


def _send(request: HttpRequest, chart_id: UUID, form: PhotoForm) -> list[str]:
    """Send the poses of a valid form, all or none; the errors of a file go to its own field."""
    data = form.cleaned_data
    sent: list[str] = []
    try:
        with transaction.atomic():
            for pose in PHOTO_POSES:
                if not data[pose]:
                    continue
                try:
                    PhotoService().add_photo(
                        actor=request.user,
                        chart_id=chart_id,
                        pose=pose,
                        taken_on=data["taken_on"],
                        stream=data[pose],
                        note=data["note"],
                        idempotency_key=uuid4().hex,
                    )
                except InvalidInput as error:
                    for field, texts in error.errors.items():
                        for text in texts:
                            form.add_error(pose if field == "file" else field if field in form.fields else None, text)
                    raise
                sent.append(pose)
    except NotFound:
        raise Http404 from None
    except Forbidden:
        form.add_error(None, gettext("Você não pode enviar fotos neste prontuário."))
    except InvalidInput:
        pass
    return [] if form.errors else sent


def _measures_beside(request: HttpRequest, chart_id: UUID, before: Any, after: Any) -> dict[str, Any] | None:
    """The finalized assessment nearest to each photograph, side by side; ``None`` when it is the same for both."""
    headers = comparison.standing(AssessmentService().assessments(actor=request.user, chart_id=chart_id))
    if not headers:
        return None

    def nearest(photo: Any) -> Any:
        return min(headers, key=lambda item: abs(timezone.localdate(item.assessed_at) - photo.taken_on))

    first, last = nearest(before), nearest(after)
    if first.sysid == last.sysid:
        return None
    rows = []
    for label, name, unit in (
        (gettext("Peso"), "weight_kg", "kg"),
        (gettext("Cintura"), "waist_cm", "cm"),
        (gettext("Gordura"), "fat_percent", "%"),
    ):
        old, new = getattr(first, name), getattr(last, name)
        if old is None and new is None:
            continue
        delta = comparison.fat_difference(last, first) if name == "fat_percent" else comparison.difference(new, old)
        rows.append(
            {
                "label": label,
                "before": comparison.quantity(old, unit),
                "after": comparison.quantity(new, unit),
                "change": comparison.signed(delta, unit),
            }
        )
    return {"before": first, "after": last, "rows": rows} if rows else None


def _by_day(everything: list[Any]) -> list[dict[str, Any]]:
    """The photographs day by day, newest first, each day with its poses in the order of the poses."""
    days: dict[Any, dict[str, Any]] = {}
    for photo in everything:
        row = days.setdefault(photo.taken_on, {"day": photo.taken_on, "poses": [], "notes": []})
        row["poses"].append({"photo": photo, "label": POSE_LABELS[photo.pose]})
        if photo.note and photo.note not in row["notes"]:
            row["notes"].append(photo.note)
    for row in days.values():
        row["poses"].sort(key=lambda item: PHOTO_POSES.index(item["photo"].pose))
    return sorted(days.values(), key=lambda row: row["day"], reverse=True)


@never_cache
@clinic_page()
def photos(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """The photographs of a chart: a pose in two dates (the oldest and the newest by default) with the measures
    of those dates, the form that sends a day's poses and the list by day."""
    service = PhotoService()
    try:
        writable, patient_id = chart_writable(request, chart_id)
    except NotFound:
        raise Http404 from None
    today = clinic_today(actor=request.user)
    form = PhotoForm(request.POST or None, request.FILES or None, today=today)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            sent = _send(request, chart_id, form)
            if sent:
                messages.success(
                    request,
                    ngettext(
                        "%(count)s foto enviada ao prontuário.", "%(count)s fotos enviadas ao prontuário.", len(sent)
                    )
                    % {"count": len(sent)},
                )
                return redirect(f"{request.path}?pose={sent[0]}")
    try:
        everything = list(service.photos(actor=request.user, chart_id=chart_id))
    except NotFound:
        raise Http404 from None
    pose = request.GET.get("pose", "front")
    if pose not in PHOTO_POSES:
        pose = "front"
    of_pose = sorted((photo for photo in everything if photo.pose == pose), key=lambda photo: photo.taken_on)
    before = _pick(of_pose, request.GET.get("before", "")) or (of_pose[0] if of_pose else None)
    after = _pick(of_pose, request.GET.get("after", "")) or (of_pose[-1] if len(of_pose) > 1 else None)
    shown = []
    for label, photo in ((gettext("Antes"), before), (gettext("Depois"), after)):
        if photo is None:
            continue
        try:
            url = service.photo_url(actor=request.user, photo_id=photo.sysid)
        except NotFound:
            url = ""
        shown.append({"label": label, "photo": photo, "url": url})
    return render(
        request,
        "med_nutrition/photos.html",
        {
            **frame(
                request, organization_id, patient_id=patient_id, chart_id=chart_id, title=gettext("Fotos de evolução")
            ),
            "chart_id": chart_id,
            "form": form,
            "days": _by_day(everything),
            "of_pose": of_pose,
            "pose": pose,
            "pose_label": str(POSE_LABELS[pose]),
            "pose_options": [
                {"label": POSE_LABELS[code], "url": f"?pose={code}", "current": code == pose} for code in PHOTO_POSES
            ],
            "before": before,
            "after": after,
            "shown": shown,
            "measures": _measures_beside(request, chart_id, before, after) if before and after else None,
            "writable": writable,
        },
        status=status,
    )


@never_cache
@require_POST
@clinic_page()
def photo_withdraw(request: HttpRequest, organization_id: UUID, chart_id: UUID, photo_id: UUID) -> HttpResponse:
    try:
        revision = int(request.POST.get("revision", "0") or 0)
    except ValueError:
        revision = 0
    try:
        with transaction.atomic():
            PhotoService().withdraw_photo(actor=request.user, photo_id=photo_id, expected_revision=revision)
    except NotFound:
        raise Http404 from None
    except (Conflict, Forbidden, InvalidInput):
        messages.error(request, gettext("A foto não pôde ser retirada. Recarregue a página e repita."))
    else:
        messages.success(request, gettext("Foto retirada da comparação; o anexo continua no prontuário."))
    return redirect("med_nutrition:photos", organization_id, chart_id)
