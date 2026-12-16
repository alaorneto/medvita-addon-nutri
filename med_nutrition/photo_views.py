"""Photographs of evolution by pose (RF-13, #93): send, compare two dates of a pose side by side, withdraw.

The file is an attachment of the chart in the Core; the page asks its address only for the two photographs
it shows, so each one shown goes to the chart's trail. The address carries only ``sysid`` and the pose.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from django import forms
from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.views import tenant_page

from .service_api import PHOTO_POSES, PhotoService

POSE_LABELS = {"front": _("Frente"), "side": _("Perfil"), "back": _("Costas")}


class PhotoForm(forms.Form):
    pose = forms.ChoiceField(label=_("Pose"), choices=[(code, POSE_LABELS[code]) for code in PHOTO_POSES])
    taken_on = forms.DateField(label=_("Data da foto"), widget=forms.DateInput(attrs={"type": "date"}))
    file = forms.FileField(label=_("Foto"), help_text=_("JPEG ou PNG, até 20 MB. O arquivo fica no prontuário."))
    note = forms.CharField(label=_("Observação"), max_length=200, required=False)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["file"].widget.attrs["accept"] = "image/jpeg,image/png"
        if not self.is_bound:
            self.initial.setdefault("taken_on", timezone.localdate())


def _pick(photos: list[Any], wanted: str) -> Any:
    for photo in photos:
        if str(photo.sysid) == wanted:
            return photo
    return None


@never_cache
@tenant_page()
def photos(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """The photographs of a chart: the comparison of a pose (the oldest and the newest by default) and the list."""
    service = PhotoService()
    form = PhotoForm()
    if request.method == "POST":
        form = PhotoForm(request.POST, request.FILES)
        if form.is_valid():
            data = form.cleaned_data
            try:
                with transaction.atomic():
                    service.add_photo(
                        actor=request.user,
                        chart_id=chart_id,
                        pose=data["pose"],
                        taken_on=data["taken_on"],
                        stream=data["file"],
                        note=data["note"],
                        idempotency_key=uuid4().hex,
                    )
            except NotFound:
                raise Http404 from None
            except Forbidden:
                form.add_error(None, gettext("Você não pode enviar fotos neste prontuário."))
            except InvalidInput as error:
                for field, texts in error.errors.items():
                    for text in texts:
                        form.add_error(field if field in form.fields else None, text)
            else:
                messages.success(request, gettext("Foto enviada ao prontuário."))
                return redirect(f"{request.path}?pose={data['pose']}")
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
    pose_label = str(POSE_LABELS[pose])
    rows = [{"photo": photo, "pose": POSE_LABELS[photo.pose]} for photo in everything]
    tabs = [{"label": POSE_LABELS[code], "url": f"?pose={code}", "current": code == pose} for code in PHOTO_POSES]
    return render(
        request,
        "med_nutrition/photos.html",
        {
            "organization_id": organization_id,
            "chart_id": chart_id,
            "form": form,
            "rows": rows,
            "of_pose": of_pose,
            "pose": pose,
            "pose_label": pose_label,
            "pose_tabs": tabs,
            "before": before,
            "after": after,
            "shown": shown,
        },
    )


@never_cache
@require_POST
@tenant_page()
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
