"""
Email digest sent at the end of a ``--detect-only`` import run.

Summarizes the ``PendingPretalxChange`` rows produced (or refreshed) during the current run so
admins know to open the admin and triage. Only sent when at least one of those rows has not been
emailed before, so a cron job does not repeat the same open queue every few minutes.

Uses Django's ``send_mail`` so it works with whatever email backend the project is configured to
use: ``django-anymail`` for Mailgun in production, the console backend in dev.
"""

from typing import TYPE_CHECKING

from django.conf import settings
from django.core.mail import send_mail
from django.db.models import Q
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from talks.models import PendingPretalxChange


if TYPE_CHECKING:
    from talks.management.commands._pretalx.context import ImportContext


#: Subject line shown to the recipient. Kept English-only to play nicely with
#: mail-client thread grouping; localized strings differ per recipient locale.
_SUBJECT_TEMPLATE = "[PyConDE/PyData] {new} new Pretalx change(s) detected for {event}"


def maybe_send_digest(
    detected_changes: list[PendingPretalxChange],
    ctx: ImportContext,
) -> bool:
    """
    Send a summary email when *detected_changes* holds at least one change not yet emailed.

    Every detect run re-detects the whole open queue, so sending on any non-empty list would mail
    the same open rows again on every cron tick. A row counts as new while its ``notified_at`` is
    null; the importer clears it again when the diff itself changes. The email still lists the whole
    queue, with the new rows marked, so the recipient sees the full picture.

    Returns ``True`` if an email was actually dispatched. No-ops when nothing is new or when the
    project has no recipients configured. Rows are only marked as notified after a successful send,
    so a mail failure is retried on the next run.
    """
    new_changes = [change for change in detected_changes if change.notified_at is None]
    if not new_changes:
        return False

    recipients = _resolve_recipients()
    if not recipients:
        return False

    event_label = ctx.event_obj.slug if ctx.event_obj is not None else "(no event)"
    subject = _SUBJECT_TEMPLATE.format(new=len(new_changes), event=event_label)
    body = _build_body(detected_changes, {change.pk for change in new_changes})

    send_mail(
        subject=subject,
        message=body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=recipients,
        fail_silently=False,
    )
    _mark_notified(detected_changes)
    return True


def _mark_notified(changes: list[PendingPretalxChange]) -> None:
    """
    Stamp ``notified_at`` on every emailed row, in memory and in the database.

    A row that another run detected again while this email went out is left alone. That run may have
    found a new diff and reset ``notified_at``, and stamping it here would mark a diff as emailed
    that this email never showed. The other run reports it (or retries it) by itself.
    """
    now = timezone.now()
    unchanged = Q()
    for change in changes:
        unchanged |= Q(pk=change.pk, last_detected_at=change.last_detected_at)
    # A queryset update skips ``auto_now``, so ``last_detected_at`` keeps meaning "last detected".
    PendingPretalxChange.objects.filter(unchanged).update(notified_at=now)
    for change in changes:
        change.notified_at = now


def _resolve_recipients() -> list[str]:
    """
    Pick the recipient list from settings.

    ``PRETALX_DIGEST_RECIPIENTS`` wins when present (an empty list explicitly means "do not email
    anyone"). Falling back to Django's ``ADMINS`` only kicks in when the setting is absent or set to
    ``None``.
    """
    configured = getattr(settings, "PRETALX_DIGEST_RECIPIENTS", None)
    if configured is not None:
        return list(configured)
    admins = getattr(settings, "ADMINS", [])
    return [addr for _, addr in admins]


def _build_body(detected_changes: list[PendingPretalxChange], new_pks: set[int]) -> str:
    """Render a plain-text body listing each pending row's summary plus an admin link."""
    total = len(detected_changes)
    lines = [
        "Hi,",
        "",
        f"{len(new_pks)} new Pretalx change(s) detected, {total} pending in total need review:",
        "",
    ]
    lines.extend(
        f"  - {'[NEW] ' if change.pk in new_pks else ''}{change.summarize()}"
        for change in detected_changes
    )

    admin_url = _safe_admin_url()
    if admin_url:
        lines.extend(["", f"Review them at: {admin_url}"])

    lines.extend(["", "- The Pretalx importer"])
    return "\n".join(lines)


def _safe_admin_url() -> str:
    """Return the absolute admin URL or ``""`` when SITE_URL/reverse fails."""
    try:
        path = reverse("admin:talks_pendingpretalxchange_changelist")
    except NoReverseMatch:
        return ""
    base = getattr(settings, "SITE_URL", "")
    return f"{base.rstrip('/')}{path}" if base else path
