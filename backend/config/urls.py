"""Root URL routing for TSETMC Options Platform API."""
from django.conf import settings
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("market.urls")),
]

if getattr(settings, "DRF_BROWSABLE_API", settings.DEBUG):
    urlpatterns.append(path("api-auth/", include("rest_framework.urls")))
