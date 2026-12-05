"""Models for opt-in attendee Open Spaces, BoF, and Lightning Talk signups."""

from typing import TYPE_CHECKING, ClassVar

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


if TYPE_CHECKING:
    from django.utils.functional import _StrPromise as StrOrPromise


MAX_OPEN_SPACE_TITLE_LENGTH = 200
MAX_OPEN_SPACE_DESCRIPTION_LENGTH = 2000
MAX_OPEN_SPACE_LOCATION_LENGTH = 120


class OpenSpaceSession(models.Model):
    """Attendee-proposed Open Space, Birds of a Feather, or Lightning Talk session."""

    class Kind(models.TextChoices):
        """Session format on the hallway-track board."""

        OPEN_SPACE = "open_space", _("Open Space")
        BOF = "bof", _("Birds of a Feather")
        LIGHTNING = "lightning", _("Lightning Talk")

    event = models.ForeignKey(
        "events.Event",
        on_delete=models.CASCADE,
        related_name="open_space_sessions",
    )
    proposer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="proposed_open_spaces",
    )
    kind = models.CharField(
        max_length=20,
        choices=Kind.choices,
        default=Kind.OPEN_SPACE,
    )
    title = models.CharField(max_length=MAX_OPEN_SPACE_TITLE_LENGTH)
    description = models.TextField(blank=True, max_length=MAX_OPEN_SPACE_DESCRIPTION_LENGTH)
    room_or_location = models.CharField(
        max_length=MAX_OPEN_SPACE_LOCATION_LENGTH,
        blank=True,
        default="",
    )
    starts_at = models.DateTimeField(null=True, blank=True)
    interested_users = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="interested_open_spaces",
    )
    is_cancelled = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        """Metadata for OpenSpaceSession."""

        verbose_name = _("Open space session")
        verbose_name_plural = _("Open space sessions")
        ordering: ClassVar[list[str]] = ["is_cancelled", "starts_at", "-created_at"]

    def __str__(self) -> str:
        """Return a readable event-scoped session label."""
        return f"{self.event.slug}: {self.title}"

    @property
    def proposer_display_name(self) -> StrOrPromise:
        """Return a privacy-safe public display name for the session proposer."""
        return self.proposer.label(obfuscate=True) or _("Attendee")
