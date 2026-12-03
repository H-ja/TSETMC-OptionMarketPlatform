"""Django AppConfig for the TSETMC Options market metadata & analytics app."""
from django.apps import AppConfig


class MarketConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "market"
    verbose_name = "TSETMC Options Market & Pipeline Registry"
