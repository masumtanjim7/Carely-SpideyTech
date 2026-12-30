from django.urls import path

from apps.bookings.realtime_views import (
    CallAnswerView,
    CallEndView,
    CallInitiateView,
)

urlpatterns = [
    path("initiate/", CallInitiateView.as_view(), name="call-initiate"),
    path("<uuid:pk>/answer/", CallAnswerView.as_view(), name="call-answer"),
    path("<uuid:pk>/end/", CallEndView.as_view(), name="call-end"),
]
