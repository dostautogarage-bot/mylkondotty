from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("accounts/", views.account_list, name="list"),
    path("accounts/new/", views.account_create, name="create"),
    path("accounts/directory/", views.account_detail_list, name="directory"),
    path("accounts/photo/", views.upload_photo, name="upload_photo"),
    path("accounts/<int:pk>/reset-password/", views.account_reset_password, name="reset_password"),
    path("accounts/<int:pk>/edit/", views.account_edit, name="edit"),
    path("accounts/<int:pk>/toggle-admin-readonly/", views.account_toggle_admin_readonly, name="toggle_admin_readonly"),
    path("accounts/<int:pk>/delete/", views.account_delete, name="delete"),
    path("panchayats/", views.panchayat_list, name="panchayats"),
    path("panchayats/new/", views.panchayat_create, name="panchayat_create"),
    path("panchayats/<int:pk>/edit/", views.panchayat_edit, name="panchayat_edit"),
    path("panchayats/<int:pk>/delete/", views.panchayat_delete, name="panchayat_delete"),
    path("units/", views.unit_list, name="units"),
    path("units/new/", views.unit_create, name="unit_create"),
    path("units/<int:pk>/edit/", views.unit_edit, name="unit_edit"),
    path("units/<int:pk>/delete/", views.unit_delete, name="unit_delete"),
]
