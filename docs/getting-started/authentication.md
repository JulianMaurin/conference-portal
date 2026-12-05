---
icon: lucide/shield
---

# Authentication

The app has three ways to sign in, built on [django-allauth] and a custom user model:

- **Passwordless email codes** for regular attendees and staff. No passwords.
- **Discord OAuth** with guild membership and role-based access, as an optional alternative.
- **A password** for superusers (admins), used for the Django admin site.

The custom user model
([`users/models.py`](https://github.com/PioneersHub/conference-portal/blob/main/users/models.py))
uses the email address as the username. Regular and staff accounts are created with an unusable
password, so the only way they can authenticate is the email-code flow (or Discord). Only superusers
have a usable password, enforced in `CustomUser.save()`.

## Passwordless email login

Regular attendees never set a password. They request a one-time login code, which is emailed to
them, and enter it to sign in. This is configured through allauth's login-by-code feature
(`ACCOUNT_LOGIN_BY_CODE_ENABLED = True`, login method `email`).

### The login flow

```mermaid
sequenceDiagram
    actor User
    participant App as Talks app
    participant API as Validation API
    participant Mail as Email (Mailpit in dev)

    User->>App: Enter email, pick event
    App->>App: is_email_authorized()?
    alt Whitelisted or superuser
        App-->>App: Allowed
    else Already linked to event
        App-->>App: Allowed
    else Needs validation
        App->>API: Validate email for event
        API-->>App: valid / not valid
    end
    App->>App: Create user if new, keep event access in session
    App->>Mail: Send one-time login code
    User->>Mail: Read the code
    User->>App: Submit code
    App->>App: Verify email, link to event
    App-->>User: Logged in
```

### Authorization before a code is sent

A code is only sent to an authorized email. The custom login view
([`CustomRequestLoginCodeView`](https://github.com/PioneersHub/conference-portal/blob/main/users/views.py))
and the account adapter
([`AccountAdapter.is_email_authorized`](https://github.com/PioneersHub/conference-portal/blob/main/users/adapters.py))
apply this order:

1. **Whitelist or superuser.** Emails in `AUTHORIZED_EMAILS_WHITELIST`, and any existing superuser,
    are always allowed. The whitelist is matched with case and surrounding spacing ignored, so a
    capitalized entry or the space after a comma still counts.
2. **Already linked to the selected event.** An active user already associated with the chosen event
    is allowed straight away.
3. **Validation API.** Otherwise the email is checked against the event's `validation_api_url` (or
    the `EMAIL_VALIDATION_API_URL_FALLBACK`). On success, a brand-new user is created so that the
    login code can be sent.

Submitting the form changes no account. The email is only typed at that point, so the event link,
the ticket row, the display name, and staff rights from the ticket are kept in the session. They are
applied when the person enters the login code, and only to an account that owns that email. They
expire with the code, after `ACCOUNT_LOGIN_BY_CODE_TIMEOUT`. Open registration is checked again at
that moment, so it grants nothing if the event is no longer public. A new account also starts with
an unverified email, which allauth marks verified when the code is entered.

Deactivated accounts are denied up front, before any validation API call or event re-linking, so a
banned user cannot slip back in. If no validation API is configured, non-privileged emails are
denied.

!!! note "Event selection on login"

    The login page shows an event picker built from active events, defaulting to `DEFAULT_EVENT`. The
    chosen event is stored on the adapter and in the session, and it determines which validation API is
    called and which event a new user is linked to.

### Ticket details from the validation API

With each request, the app sends `"include": ["name", "ticket_id", "is_organizer", "is_volunteer"]`.
The validation API then returns these details next to `valid`. When a ticket validates, the app
copies them onto the account:

- The name fills a blank `display_name`. A display name that the user chose on the profile page is
    never overwritten. The app ignores a name that is longer than 100 characters or that fails the
    display name checks.
- The ticket id becomes a `Ticket` record for the selected event. If the ticket id is already
    recorded for another user, the app logs a warning and leaves the record alone. An administrator
    then decides which account keeps it.
- If `is_organizer` or `is_volunteer` is `true`, the app adds the event to the user's
    `staff_events`. The user then moderates the Q&A of that event and can chair its sessions. The
    app trusts these flags only from the event's own `validation_api_url`. An answer from
    `EMAIL_VALIDATION_API_URL_FALLBACK` covers every event without an API of its own, so its flags
    are ignored. For those events, an administrator adds the event to `staff_events`.

The app never removes these details. A later answer without a flag does not remove `staff_events`,
because administrators also set that field by hand.

The app reads the details only when it calls the validation API. It calls the API when a user logs
in to an event for the first time, not when the user is already linked to that event. A public event
does not call the API, so it gives no details. An older validation API ignores `include` and answers
with `valid` alone, and then the app copies nothing.

### Code lifetime and rate limits

| Behaviour          | Setting / value                                                                              |
| ------------------ | -------------------------------------------------------------------------------------------- |
| Code validity      | `ACCOUNT_LOGIN_BY_CODE_TIMEOUT` (default 300 seconds).                                       |
| Code attempts      | `ACCOUNT_LOGIN_BY_CODE_MAX_ATTEMPTS` (3).                                                    |
| Code requests      | 5 per 5 minutes per email, and `LOGIN_CODE_IP_RATE_LIMIT` per IP (default 60 per 5 minutes). |
| Failed logins      | 5 per 5 minutes, per account.                                                                |
| Email confirmation | 3 per 3 minutes, per account.                                                                |

Most limits count per account only. At the venue, thousands of attendees share one public IP, and a
per-IP limit would lock all of them out at once. Code requests are the exception. They also have a
loose per-IP limit, so one host cannot sign up a long list of addresses. That limit is why
`ALLAUTH_TRUSTED_PROXY_COUNT` must be set correctly behind a reverse proxy (see
[Configuration](configuration.md)). The auth log also uses it to find the client IP. Email
confirmation is mandatory (`ACCOUNT_EMAIL_VERIFICATION = "mandatory"`), and account enumeration
protection is on (`ACCOUNT_PREVENT_ENUMERATION = True`).

!!! warning "Open question: the authorization check reveals who has a ticket"

    allauth's enumeration protection does not cover the
    [authorization check](#authorization-before-a-code-is-sent), because that check runs before allauth.
    An authorized email gets "check your inbox", and any other email gets an error. So anyone can learn
    whether an address holds a ticket for an event. The comment at the check in `users/views.py`
    describes the usual fix and its cost. The decision is still open.

## Discord OAuth

Discord is an optional second way to log in, intended for attendees and volunteers who are members
of the conference Discord server. It is handled by the social adapter
([`users/adapters_social.py`](https://github.com/PioneersHub/conference-portal/blob/main/users/adapters_social.py))
and requires the `DISCORD_*` settings.

### Guild membership and role mapping

When a user logs in via Discord, the adapter calls the Discord API
(`GET /users/@me/guilds/{guild_id}/member`, using the `guilds.members.read` scope) to read the role
ids the user holds in the configured guild. It then maps those ids back to role names using
`DISCORD_ROLES` and applies access rules:

| Setting                 | Effect                                                                          |
| ----------------------- | ------------------------------------------------------------------------------- |
| `DISCORD_GUILD_ID`      | The server membership is checked against. Not a member means login is rejected. |
| `DISCORD_ROLES`         | JSON map of role name to role id used to translate Discord roles.               |
| `DISCORD_ALLOWED_ROLES` | At least one of these role names is required to log in. Empty means no access.  |
| `DISCORD_ADMIN_ROLES`   | Holding one of these grants `is_superuser` and `is_staff`.                      |
| `DISCORD_STAFF_ROLES`   | Holding one of these grants `is_staff`.                                         |

Role-based permission grants are **additive**: the adapter only ever promotes a user from `False` to
`True`. It never removes `is_staff` or `is_superuser`, so permissions granted manually or by an
earlier login are preserved. Permissions are applied on signup, when linking Discord to an existing
email account, when a signed-in user connects Discord on the connections page, and when merging a
duplicate account. They are not applied on every later login of an already-linked account.

### Linking and merging accounts

- **Connect to an existing account.** If the Discord email is verified and already matches a
    registered `EmailAddress`, the Discord login is connected to that existing user instead of
    creating a duplicate. A verified address wins. An unverified address counts only when it is the
    account's own email. That is an account the login form created, whose code was never entered.
    The sign-in then marks the email verified, because Discord has verified it.
- **Merge a duplicate.** If an authenticated user (with an API-validated email) connects a Discord
    account that already belongs to a different orphan account, the orphan's events are transferred,
    the social account is reassigned, and the orphan user is deleted.
- **Default event.** Discord logins, and Discord accounts connected on the connections page, are
    linked to `DEFAULT_EVENT` when it is configured.
- **Inactive accounts.** Deactivated users never have permissions flipped or event links added via
    Discord, mirroring the email-code path. If the Discord email matches a deactivated account, the
    sign-in stops with the `inactive` error.
- **Unverified Discord email.** If Discord did not verify the account's email, a new Discord sign-in
    stops with the `email_unverified` error. The person can verify the email in Discord, or sign in
    with an email code.

Failed Discord logins redirect back to the login page with an error query parameter, and the page
shows a matching message:

| Error              | Cause                                                      |
| ------------------ | ---------------------------------------------------------- |
| `missing_role`     | The member holds none of the allowed roles.                |
| `not_in_server`    | The user is not a member of the Discord server (guild).    |
| `discord_error`    | The Discord API failed or sent a malformed reply.          |
| `email_unverified` | Discord did not verify the email of the Discord account.   |
| `inactive`         | The account is deactivated. This also covers email logins. |

### Disconnecting Discord safely

Because regular accounts are passwordless, a custom disconnect form
([`PasswordlessDisconnectForm`](https://github.com/PioneersHub/conference-portal/blob/main/users/forms.py))
guards against locking a user out. Removing the last Discord connection is only allowed when the
user has a verified email that is also recognized by the validation API (that is, tied to a real
ticket). A Discord-only user can add and verify a ticket email first, through the connections page
and the add-email flow in
[`users/views_connections.py`](https://github.com/PioneersHub/conference-portal/blob/main/users/views_connections.py).
The person then enters the code sent to the new email. At that point the app applies the same ticket
details as a login with that email: the event link, the ticket id, the name, and staff rights.

## Admin login with a password

Superusers (admins) do have a password and use it to access the Django admin at
`/<DJANGO_ADMIN_URL>` (default `/admin/`). Password hashing uses Argon2 (`PASSWORD_HASHERS`), and
Django's standard password validators apply.

The user admin offers three types of user to create. Each type sets its own role flags, so the form
cannot mix them up:

- A regular user is an attendee. The account has no password and no admin access.
- A staff user is a Q&A moderator and volunteer of the events picked in the form. The account has no
    password, and neither `is_staff` nor `is_superuser` is set. The events go into `staff_events`,
    and the admin adds them to the user's events as well. To give such a user admin access, set
    staff status and add them to a group.
- A superuser is an organizer with full access. The form requires a password and sets both
    `is_superuser` and `is_staff`.

The change form only shows the password hash field for superusers.

### Staff for one event

Being staff is per event. Staff status (`is_staff`) only opens the admin site, and it does not make
anyone a moderator or a volunteer. To make a user staff for an event, use the user's `staff_events`
field:

1. Open the user in the admin.
2. In the **Events** section, add the event to **Staff for events**.
3. Save the user.

The user now moderates the Q&A of that event, sees its hidden rating summaries, and can take
[staff roles](../features/staffing.md) in its sessions. At every other event, the user stays a
regular attendee. The admin also adds the event to the user's events, because staff must be able to
open the event that they moderate.

A ticket whose validation answer says `is_organizer` or `is_volunteer` also adds the event, but only
from the event's own validation API (see above).

Discord roles do not set `staff_events`. `DISCORD_STAFF_ROLES` grants staff status, which opens the
admin site but does not make the user staff of any event.

When this rule was introduced, migration `users.0011` made every user with staff status (who is not
a superuser) staff for the events they were a member of. That kept their volunteering. Moderating
events they held no ticket for was not carried over.

## Display names and privacy

Each user has an optional `display_name` shown publicly when asking questions. It is validated
([`users/validators.py`](https://github.com/PioneersHub/conference-portal/blob/main/users/validators.py))
to require at least two visible characters, reject invisible Unicode (zero-width spaces and
similar), and require at least one letter or digit. When the display name is blank, the app falls
back to the full name, then to a masked email, then to "Anonymous".

The display name can also come from the ticket, as described in
[Ticket details from the validation API](#ticket-details-from-the-validation-api).

### Email privacy in logs

Attendee emails are personal data, so the project avoids writing them in the clear:

- **Hashed in logs.** When `LOG_EMAIL_HASH=True` (the default), authentication and account events
    log a keyed SHA-256 hash (HMAC) of the email via `hash_email()` in
    [`utils/email_utils.py`](https://github.com/PioneersHub/conference-portal/blob/main/utils/email_utils.py),
    not the address itself. Auth events go to a dedicated rotating `auth.log`.
- **Masked in public output.** Where an email might be shown to other users (for example a Q&A
    author line falling back to the email), `obfuscate_email()` masks it, turning
    `john.doe@example.com` into `j***e@e***e.com`.
- **Sentry.** `SENTRY_SEND_DEFAULT_PII` defaults to `False`, so user identifiers, cookies, and
    request bodies are not sent to Sentry unless explicitly enabled.

## Test users in development

`scripts/dev-setup.sh` creates these accounts (see [Getting started](index.md)):

| Email               | Login method       | Notes                                           |
| ------------------- | ------------------ | ----------------------------------------------- |
| `user1@example.com` | Email code         | Regular attendee. Read the code in Mailpit.     |
| `user2@example.com` | Email code         | Regular attendee.                               |
| `mod@example.com`   | Email code         | Staff of one event (`staff_events`).            |
| `admin@example.com` | Password (`admin`) | Superuser. Use for the admin site at `/admin/`. |

In development, all login-code emails are captured by Mailpit at <http://localhost:8025>, so you can
read codes without a real mailbox. The `admin`/`admin` credentials and the insecure default secret
key are for local use only and must never be used in production.

[django-allauth]: https://docs.allauth.org/
