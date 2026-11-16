"""Helpers shared by the staffing test modules (kept out of conftest so they can be imported)."""

from typing import TYPE_CHECKING, Protocol

from django.utils import timezone


if TYPE_CHECKING:
    from datetime import datetime

    from staffing.models import Shift
    from talks.models import Room, Talk


def morning() -> datetime:
    """Return today at 10:00 so date resolution is stable and never straddles midnight."""
    return timezone.now().replace(hour=10, minute=0, second=0, microsecond=0)


class TalkFactory(Protocol):
    """Signature of the ``make_talk`` fixture."""

    def __call__(
        self,
        title: str = ...,
        *,
        room: Room | None = ...,
        offset: int = ...,
        minutes: int = ...,
    ) -> Talk:
        """Create a talk starting ``offset`` minutes after 10:00 and lasting ``minutes``."""
        ...  # pragma: no cover


class ShiftFactory(Protocol):
    """Signature of the ``make_shift`` fixture."""

    def __call__(self, *, offset: int = ..., minutes: int = ..., slots: int = ...) -> Shift:
        """Create a reception shift starting ``offset`` minutes after 10:00."""
        ...  # pragma: no cover
