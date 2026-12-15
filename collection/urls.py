from django.urls import path

from . import views

app_name = "collection"

urlpatterns = [
    path("collections/", views.collection_list, name="list"),
    path("collections/new/", views.collection_create, name="create"),
    path("collections/done/<uuid:key>/", views.collection_done, name="done"),
    path("collections/<int:pk>/", views.collection_detail, name="detail"),
    path("collections/<int:pk>/edit/", views.collection_edit, name="edit"),
    path("collections/<int:pk>/delete/", views.collection_delete, name="delete"),
    path("recipients/<int:pk>/edit/", views.recipient_edit, name="recipient_edit"),
    path("recipients/<int:pk>/delete/", views.recipient_delete, name="recipient_delete"),
    path("recipients/", views.recipient_list, name="recipients"),
    path("recipients/<int:pk>/", views.recipient_detail, name="recipient_detail"),
    path("recipients/<int:pk>/add-ticket/", views.recipient_add_ticket, name="add_ticket"),
    path("money/", views.submission_list, name="submissions"),
    path("money/new/", views.submission_create, name="submission_new"),
    path("money/<int:pk>/approve/", views.submission_decide, {"decision": "approve"}, name="submission_approve"),
    path("money/<int:pk>/reject/", views.submission_decide, {"decision": "reject"}, name="submission_reject"),
]
