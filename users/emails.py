"""
Centralized helpers for keeping ``CustomUser.email`` and allauth ``EmailAddress`` in sync.

Multiple flows (connecting a ticket email, editing a user's email in Django Admin) need to promote
an address to verified primary without leaving the account with zero primary addresses if a
uniqueness constraint fires. Keeping the atomic promotion in one place guarantees both flows
preserve the exact same invariants.
"""

from typing import TYPE_CHECKING

from allauth.account.models import EmailAddress
from django.db import transaction


if TYPE_CHECKING:
    from users.models import CustomUser


@transaction.atomic
def promote_primary_email(
    user: CustomUser,
    email: str,
    *,
    sync_user_email: bool = True,
) -> EmailAddress:
    """
    Mark *email* as *user*'s verified primary ``EmailAddress`` and optionally sync ``user.email``.

    Atomic because demoting the previous primary runs before the writes that can fail on allauth's
    verified-email uniqueness constraint or ``CustomUser.email`` uniqueness.
    """
    EmailAddress.objects.filter(user=user, primary=True).exclude(email__iexact=email).update(
        primary=False,
    )

    email_obj, created = EmailAddress.objects.get_or_create(
        user=user,
        email__iexact=email,
        defaults={"email": email, "verified": True, "primary": True},
    )
    if not created:
        update_fields: list[str] = []
        if email_obj.email != email:
            email_obj.email = email
            update_fields.append("email")
        if not email_obj.verified:
            email_obj.verified = True
            update_fields.append("verified")
        if not email_obj.primary:
            email_obj.primary = True
            update_fields.append("primary")
        if update_fields:
            email_obj.save(update_fields=update_fields)

    if sync_user_email and user.email.lower() != email.lower():
        user.email = email
        user.save(update_fields=["email"])

    return email_obj
