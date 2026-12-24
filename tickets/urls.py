from django.urls import path

from . import views

app_name = "tickets"

urlpatterns = [
    path("allocations/", views.allocation_overview, name="allocations"),
    path("allocations/<int:pk>/", views.allocate, name="allocate"),
    path("allocations/<int:pk>/assign-pending/", views.allocate_pending, name="allocate_pending"),
    path("allocations/<int:pk>/release/", views.release, name="release"),
    path("coupons/configure/", views.configure, name="configure"),
    path("coupons/books/", views.books_overview, name="books"),
    path("status/", views.ticket_status, name="status"),
    path("status/<int:panchayat_id>/", views.ticket_status, name="status_panchayat"),
    path("tickets/", views.my_tickets, name="list"),
]
