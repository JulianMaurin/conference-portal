"""App configuration for the staffing module (volunteer roles, availability, and allocation)."""

from django.apps import AppConfig


class StaffingConfig(AppConfig):
    """Configuration for the staffing application."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "staffing"
    verbose_name = "Staffing"

    def ready(self) -> None:
        """Django app initialization hook: connect signal handlers."""
        from . import signals  # noqa: F401, PLC0415

        return super().ready()
