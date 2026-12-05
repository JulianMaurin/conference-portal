"""
Event access that a login or an added email earns, held until the person proves they own the email.

Both flows ask the ticket API about an email that anyone can type. The answer used to land on the
account at once: event membership, a ticket row, a display name, staff rights. So submitting someone
else's address was enough to change their account, before any code had been confirmed. The answer is
now kept in the session as a ``PendingAccess`` and applied only once the code is confirmed: by
``apply_pending_login_access`` when the login completes, and by the add-email confirmation view.
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from allauth.account.authentication import AUTHENTICATION_METHODS_SESSION_KEY
from allauth.account.models import EmailAddress
from django.conf import settings
from django.utils import timezone

from events.models import Event
from users.models import EventAccessGrant, grant_event_access
from users.ticket_details import TicketDetails


if TYPE_CHECKING:
    from django.http import HttpRequest

    from users.models import CustomUser


# Session key for what a login earns. Holds the email it was earned for, so the access lands only
# on an account that owns that address once the login completes.
LOGIN_SESSION_KEY = "pending_login_access"


@dataclass(frozen=True, slots=True)
class PendingAccess:
    """What one authorized email earns: access to an event, and the details its ticket carried."""

    event_id: int | None = None
    source: str = ""
    ticket: TicketDetails = field(default_factory=TicketDetails)

    def to_session(self) -> dict[str, Any]:
        """Return a JSON-safe form, for the session."""
        return {"event_id": self.event_id, "source": self.source, "ticket": asdict(self.ticket)}

    @classmethod
    def from_session(cls, data: object) -> PendingAccess | None:
        """Rebuild one from ``to_session`` output; None when *data* is missing or malformed."""
        if not isinstance(data, dict):
            return None
        try:
            return cls(
                event_id=data.get("event_id"),
                source=str(data.get("source", "")),
                ticket=TicketDetails(**data.get("ticket", {})),
            )
        except TypeError:
            return None

    def apply(self, user: CustomUser) -> None:
        """
        Give *user* the event access and copy the ticket details onto them.

        The event is looked up again, so an event deactivated in the meantime grants nothing, and
        neither does open registration on an event that is no longer public. Without an event only
        the name from the ticket applies.
        """
        event = Event.objects.filter(pk=self.event_id, is_active=True).first()
        if (
            event is not None
            and self.source == EventAccessGrant.Source.OPEN_REGISTRATION
            and event.visibility != Event.Visibility.PUBLIC
        ):
            event = None
        if event is not None and self.source:
            grant_event_access(user, event, self.source)
        self.ticket.apply(user, event)


def remember_login_access(request: HttpRequest, email: str, pending: PendingAccess) -> None:
    """
    Keep what the login for *email* earns until the login completes, or the code expires.

    The expiry matches the login code's. A login that completes after that did not come from this
    code, so it should not pick up access that was checked back then.
    """
    timeout = getattr(settings, "ACCOUNT_LOGIN_BY_CODE_TIMEOUT", 180)
    expires = timezone.now() + timedelta(seconds=timeout)
    request.session[LOGIN_SESSION_KEY] = {
        "email": email.lower(),
        "expires": expires.isoformat(),
        **pending.to_session(),
    }


def clear_login_access(request: HttpRequest | None) -> None:
    """Drop any stashed login-code access from *request*'s session."""
    if request is not None and hasattr(request, "session"):
        request.session.pop(LOGIN_SESSION_KEY, None)


def _expired(data: dict[str, Any]) -> bool:
    """Return whether stored pending access is past its expiry; one without a valid expiry is."""
    try:
        return timezone.now() > datetime.fromisoformat(str(data.get("expires")))
    except ValueError, TypeError:
        return True


def _confirmed_by_code(request: HttpRequest, email: str) -> bool:
    """
    Return whether the completed login proved *email* with a login code.

    ``user_logged_in`` fires for every login path (email code, Discord OAuth, admin password).
    Checking allauth's most recent authentication record ensures that a social login on the same
    browser session cannot claim pending access that was stashed for an unconfirmed email-code
    attempt (for example, a stale verified address the user no longer controls).
    """
    records = request.session.get(AUTHENTICATION_METHODS_SESSION_KEY)
    if not isinstance(records, list) or not records:
        return False
    latest = records[-1]
    return (
        isinstance(latest, dict)
        and latest.get("method") == "code"
        and str(latest.get("email", "")).lower() == email
    )


def apply_pending_login_access(request: HttpRequest | None, user: CustomUser) -> None:
    """
    Apply what the login earned once a login code has proven *email* for *user*.

    Called on ``user_logged_in``. Both the authentication method (a login code for that exact
    address) and account ownership are checked, so a Discord or password login in the same session
    can never claim access from an abandoned code request.
    """
    if request is None or not hasattr(request, "session"):
        return
    data = request.session.pop(LOGIN_SESSION_KEY, None)
    pending = PendingAccess.from_session(data)
    if pending is None or not isinstance(data, dict) or _expired(data):
        return
    email = str(data.get("email", "")).lower()
    if not email or not _confirmed_by_code(request, email):
        return
    owns_email = user.email.lower() == email or (
        EmailAddress.objects.filter(user=user, email__iexact=email, verified=True).exists()
    )
    if owns_email:
        pending.apply(user)
