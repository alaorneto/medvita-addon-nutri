"""Pages of the food app (docs/spec.md, "Telas")."""

from django.urls import path

from . import views

app_name = "med_foods"
urlpatterns = [
    path("", views.home, name="home"),
]
