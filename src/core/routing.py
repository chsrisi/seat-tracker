from django.urls import path

from .consumers import SeatConsumer

websocket_urlpatterns = [
    path("ws/seats/", SeatConsumer.as_asgi()),
]
