from django.urls import path
from django.views.i18n import set_language

from . import views

app_name = "core"

urlpatterns = [
    path("manifest.webmanifest", views.manifest, name="manifest"),
    path("service-worker.js", views.service_worker, name="service_worker"),
    path(".well-known/assetlinks.json", views.assetlinks, name="assetlinks"),
    path("offline/", views.offline, name="offline"),
    path("settings/", views.settings_view, name="settings"),
    path("settings/posters/add/", views.hero_poster_create, name="hero_poster_create"),
    path("settings/posters/<int:pk>/toggle/", views.hero_poster_toggle, name="hero_poster_toggle"),
    path("settings/posters/<int:pk>/delete/", views.hero_poster_delete, name="hero_poster_delete"),
    path("language/", set_language, name="set_language"),
]
