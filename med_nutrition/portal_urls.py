"""Pages of the patient portal (``runtime.portal_urls``): ``/portal/<org>/apps/med_nutrition/``."""

from django.urls import path

from . import portal_views

urlpatterns = [
    path("plano/", portal_views.plan, name="plan"),
    path("plano/<uuid:plan_id>/", portal_views.plan, name="plan_of"),
    path("plano/<uuid:plan_id>/pdf/", portal_views.plan_pdf, name="plan_pdf"),
    path("compras/", portal_views.shopping, name="shopping"),
    path("compras/<uuid:plan_id>/", portal_views.shopping, name="shopping_of"),
]
