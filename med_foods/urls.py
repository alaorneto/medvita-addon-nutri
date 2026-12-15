"""Pages of the food app (docs/spec.md, "Telas"): only sysids in the paths."""

from django.urls import path

from . import views

app_name = "med_foods"
urlpatterns = [
    path("", views.home, name="home"),
    path("setup/", views.setup_view, name="setup"),
    # The card of Configurações → Apps: the core guards it with apps.manage; the setup keeps its own check.
    path("screens/library/", views.library_screen, name="screen_library"),
    path("search/", views.food_search, name="food_search"),
    path("foods/<uuid:food_id>/", views.food, name="food"),
    path("own/", views.custom_foods, name="custom_foods"),
    path("own/new/", views.custom_food_new, name="custom_food_new"),
    path("own/<uuid:food_id>/", views.custom_food, name="custom_food"),
    path("own/<uuid:food_id>/edit/", views.custom_food_edit, name="custom_food_edit"),
    path("own/<uuid:food_id>/active/", views.custom_food_active, name="custom_food_active"),
    path("own/<uuid:food_id>/measures/<uuid:measure_id>/remove/", views.measure_remove, name="measure_remove"),
    path("recipes/", views.recipes, name="recipes"),
    path("recipes/new/", views.recipe_new, name="recipe_new"),
    path("recipes/<uuid:recipe_id>/", views.recipe, name="recipe"),
    path("recipes/<uuid:recipe_id>/edit/", views.recipe_edit, name="recipe_edit"),
    path("recipes/<uuid:recipe_id>/active/", views.recipe_active, name="recipe_active"),
    path("recipes/<uuid:recipe_id>/items/<uuid:item_id>/remove/", views.recipe_item_remove, name="recipe_item_remove"),
]
