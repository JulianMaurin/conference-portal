"""Management command to send pre-duty reminder emails to assigned volunteers."""

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from events.models import Event
from staffing.reminders import send_due_reminders


class Command(BaseCommand):
    """
    Send reminder emails for volunteer duties starting soon.

    Designed for periodic host cron execution (e.g. every 5 minutes). Safe to run repeatedly: each
    assignment is marked with ``reminder_sent_at`` when claimed so volunteers are reminded once.
    """

    help = "Send pre-duty reminder emails to volunteers whose duties start soon"

    def add_arguments(self, parser: CommandParser) -> None:
        """Add optional filtering and dry-run arguments."""
        parser.add_argument(
            "--event",
            default=None,
            help="Limit reminders to one active event by slug",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Count due reminders without sending emails or updating reminder_sent_at",
        )

    def handle(self, *args: Any, **options: Any) -> None:  # noqa: ARG002
        """Run due reminders and print a concise summary."""
        event_slug: str | None = options["event"]
        if event_slug is not None and not Event.objects.filter(slug=event_slug).exists():
            msg = f"No event with the slug {event_slug!r}."
            raise CommandError(msg)

        summary = send_due_reminders(event_slug=event_slug, dry_run=bool(options["dry_run"]))
        verb = "Would send" if options["dry_run"] else "Sent"
        self.stdout.write(
            f"{verb} {summary.sent} reminder(s) "
            f"(checked {summary.checked}, skipped {summary.skipped}, failed {summary.failed}).",
        )
