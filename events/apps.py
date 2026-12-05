"""App configuration for the events module."""

from django.apps import AppConfig


class EventsConfig(AppConfig):
    """Configuration for the events application."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "events"
    verbose_name = "Events"

    def ready(self) -> None:
        """Register the project-wide system checks, which have no app of their own."""
        import event_talks.checks  # noqa: F401, PLC0415
