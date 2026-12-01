from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.floor_plan, name="floor_plan"),
    path("healthz", views.healthz, name="healthz"),
    path("seats/<int:pk>/book/", views.book_seat, name="book_seat"),
    path("seats/<int:pk>/cancel/", views.cancel_booking, name="cancel_booking"),
    path("seats/<int:pk>/extend/", views.extend_booking, name="extend_booking"),
]
