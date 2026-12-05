"""
Spot local talks whose submission Pretalx no longer returns.

Pretalx normally keeps a withdrawn talk and changes its state, which the importer already handles. A
submission that is missing altogether is unusual (deleted by hand, moved to another event), so the
importer only warns about it and never deletes or hides the talk on its own.
"""

from typing import TYPE_CHECKING

from talks.management.commands._pretalx.types import UNKNOWN_CODE, VerbosityLevel
from talks.models import Talk


if TYPE_CHECKING:
    from collections.abc import Sequence

    from talks.management.commands._pretalx.context import ImportContext
    from talks.management.commands._pretalx.pretalx_models import Submission


def find_vanished_talks(
    submissions: Sequence[Submission],
    unparsable_codes: Sequence[str] | None,
    ctx: ImportContext,
) -> list[Talk]:
    """
    Return the event's talks with a Pretalx link whose code is not among *submissions*.

    *unparsable_codes* are the submissions Pretalx did return but the client could not read. They
    count as present, since their talk is still on Pretalx. The check only makes sense against the
    complete list of the event's submissions, so it returns nothing when that is not certain:

    - *unparsable_codes* is ``None``: the list did not come from a live fetch (the dev cache).
    - a skipped submission had no readable code, so any talk could be the one it belongs to.
    - Pretalx returned no submissions at all, which points to a token or URL problem rather than
      every talk having been deleted at once.
    """
    if ctx.event_obj is None or unparsable_codes is None:
        return []
    if UNKNOWN_CODE in unparsable_codes:
        ctx.log(
            "Skipping the vanished-talk check: a submission without a readable code was skipped",
            VerbosityLevel.NORMAL,
            "WARNING",
        )
        return []
    if not submissions:
        ctx.log(
            "Skipping the vanished-talk check: Pretalx returned no submissions for this event",
            VerbosityLevel.NORMAL,
            "WARNING",
        )
        return []

    # Codes are compared case-insensitively, like ``pretalx_code_q`` does for the talk lookup.
    present = {sub.code.upper() for sub in submissions} | {c.upper() for c in unparsable_codes}
    talks = Talk.objects.filter(event=ctx.event_obj).exclude(pretalx_link="").order_by("pk")
    return [
        talk for talk in talks if talk.pretalx_code and talk.pretalx_code.upper() not in present
    ]
