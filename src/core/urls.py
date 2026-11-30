from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.floor_plan, name="floor_plan"),
    path("seats/<int:pk>/toggle/", views.toggle_seat, name="toggle_seat"),
]
