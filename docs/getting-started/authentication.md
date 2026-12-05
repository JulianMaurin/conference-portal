---
icon: lucide/shield
---

# Authentication

The portal supports three sign-in methods built on [django-allauth] and a custom user model:

- Passwordless email codes for regular attendees and event staff.
- Optional Discord OAuth (Open Authorization) login with server role mapping.
- Password login for superusers on the Django Admin site.

The custom user model in
[`users/models.py`](https://github.com/PioneersHub/conference-portal/blob/main/users/models.py) uses
the email address as the login identifier. `CustomUser.save()` enforces that regular accounts carry
an unusable password and only superusers hold a real password.

## Passwordless email login

Regular attendees never create a password. They enter an email address, select an event, receive a
one-time code by email, and submit that code to sign in (`ACCOUNT_LOGIN_BY_CODE_ENABLED = True`).

### Login flow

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

[`CustomRequestLoginCodeView`](https://github.com/PioneersHub/conference-portal/blob/main/users/views.py)
and
[`AccountAdapter.is_email_authorized`](https://github.com/PioneersHub/conference-portal/blob/main/users/adapters.py)
decide whether an email address can request a code in this order:

1. Whitelist or superuser: addresses in `AUTHORIZED_EMAILS_WHITELIST` (case-insensitive, whitespace
    trimmed) and active superusers always pass.
2. Existing event membership: active users already linked to the selected event pass right away.
3. Public event: if the selected event visibility is `PUBLIC`, any valid email passes without
    calling an API.
4. Validation API: the app calls the event's `validation_api_url` (or
    `EMAIL_VALIDATION_API_URL_FALLBACK`). If valid, the app creates the account if needed and
    emails the code.

Deactivated accounts (`is_active = False`) fail before any API call or event check. If no validation
API is configured on a non-public event, non-privileged emails are refused.

Submitting the email form does not grant event access right away. The app stores the pending event
link, ticket id, display name, and staff flags in the user session. When the user submits the
emailed code, the app verifies the email address and applies those pending details. Pending data
expires with the login code after `ACCOUNT_LOGIN_BY_CODE_TIMEOUT`.

### Ticket details from the validation API

Each validation request sends `"include": ["name", "ticket_id", "is_organizer", "is_volunteer"]`.
When the API answers `valid`, the app applies the returned fields once the login code is entered:

- Name fills `display_name` only if `display_name` is blank and passes length and character rules.
    The app never overwrites a name that the user set on their profile.
- Ticket id creates a `Ticket` record for the event. If another account already holds that ticket
    id, the app logs a warning and leaves the existing record untouched.
- If `is_organizer` or `is_volunteer` is `true`, the app adds the event to `user.staff_events`. The
    app trusts these staff flags only from the event's own `validation_api_url`, never from
    `EMAIL_VALIDATION_API_URL_FALLBACK`.

The app never removes `staff_events` automatically because administrators also edit that field by
hand. Older APIs that ignore `include` return `valid` alone and copy no extra fields.

### Code lifetime and rate limits

| Behavior           | Configuration and value                                                                  |
| ------------------ | ---------------------------------------------------------------------------------------- |
| Code validity      | `ACCOUNT_LOGIN_BY_CODE_TIMEOUT` (default 300 seconds)                                    |
| Code attempts      | `ACCOUNT_LOGIN_BY_CODE_MAX_ATTEMPTS` (3 attempts)                                        |
| Code requests      | 5 per 5 minutes per email, plus `LOGIN_CODE_IP_RATE_LIMIT` per IP (default 60 per 5 min) |
| Failed logins      | 5 per 5 minutes per account                                                              |
| Email confirmation | 3 per 3 minutes per account                                                              |

Most rate limits count per account because venue attendees share one public IP address. Code
requests add a loose per-IP cap so one host cannot flood arbitrary addresses. Set
`ALLAUTH_TRUSTED_PROXY_COUNT` accurately behind Nginx so rate limits and `auth.log` read the real
client IP.

!!! warning "Account enumeration note"

    The pre-code authorization check runs before allauth's enumeration guard. An authorized address
    shows a code-sent screen while an unauthorized address shows an error, so a caller can test whether
    an email holds a ticket for an event.

## Discord OAuth

Attendees and volunteers on the conference Discord server can sign in with Discord when `DISCORD_*`
environment variables are configured. The custom adapter lives in
[`users/adapters_social.py`](https://github.com/PioneersHub/conference-portal/blob/main/users/adapters_social.py).

### Guild membership and role mapping

During Discord login, the adapter fetches the member's guild roles via
`GET /users/@me/guilds/{guild_id}/member` (scope `guilds.members.read`) and maps role IDs through
`DISCORD_ROLES`:

| Variable                | Effect                                                                     |
| ----------------------- | -------------------------------------------------------------------------- |
| `DISCORD_GUILD_ID`      | Required Discord server ID. Non-members are rejected.                      |
| `DISCORD_ROLES`         | JSON map from role name to Discord role ID.                                |
| `DISCORD_ALLOWED_ROLES` | Member must hold at least one listed role to sign in. Empty allows no one. |
| `DISCORD_ADMIN_ROLES`   | Holding a listed role grants `is_superuser` and `is_staff`.                |
| `DISCORD_STAFF_ROLES`   | Holding a listed role grants `is_staff` (Django Admin access only).        |

Discord role grants are additive: the adapter promotes flags from `False` to `True` on signup,
connect, and merge, and never strips permissions granted manually.

### Link and merge accounts

- Existing email match: if the verified Discord email matches an existing `EmailAddress`, the
    adapter connects Discord to that account instead of creating a duplicate.
- Duplicate merge: if a signed-in user connects a Discord account already tied to an orphan
    Discord-only account, `users/merge.py` moves the orphan's owned records (saved talks, ratings,
    notes, Q&A, staffing records, Open Space proposals and interests, tickets, and verified emails)
    onto the signed-in account and deletes the orphan.
- Default event: new Discord logins and newly connected Discord accounts link to `DEFAULT_EVENT`
    when configured.
- Inactive or unverified accounts: deactivated accounts stop with `inactive`. Unverified Discord
    emails stop with `email_unverified`.

Failed Discord logins redirect to the login page with an error code:

| Error              | Cause                                                     |
| ------------------ | --------------------------------------------------------- |
| `missing_role`     | Member holds none of the roles in `DISCORD_ALLOWED_ROLES` |
| `not_in_server`    | User is not a member of `DISCORD_GUILD_ID`                |
| `discord_error`    | Discord API failed or returned an invalid payload         |
| `email_unverified` | Discord email is not verified                             |
| `inactive`         | Matched portal account is deactivated                     |

### Disconnect Discord safely

Because regular accounts have no password, `PasswordlessDisconnectForm` in
[`users/forms.py`](https://github.com/PioneersHub/conference-portal/blob/main/users/forms.py) blocks
removing the last Discord login unless the account holds a verified email recognized by the ticket
validation API. Discord-only users can add and verify a ticket email first on the connected-accounts
page
([`users/views_connections.py`](https://github.com/PioneersHub/conference-portal/blob/main/users/views_connections.py)).

## Admin login with a password

Superusers sign in with a password at `/<DJANGO_ADMIN_URL>` (default `/admin/`). Passwords hash with
Argon2 (`PASSWORD_HASHERS`).

The Django Admin user creation form offers three account types:

- Regular user: attendee with no password and no admin access.
- Staff user: event moderator and volunteer with events in `staff_events`, no password, and no admin
    site flag.
- Superuser: organizer with a password, `is_superuser`, and `is_staff`.

### Staff for one event

Staff rights are scoped per event. Django's `is_staff` flag opens only the admin site and does not
grant Q&A moderation or volunteer access.

Follow these steps to make a user staff for one event:

1. Open the user record in Django Admin.
2. Under Events, add the event to Staff for events (`staff_events`).
3. Save the user.

The admin adds the event to `user.events` as well so the user can open the event they moderate. That
user can now moderate Q&A, see rating summaries, update room capacity, and volunteer on `/staffing/`
for that event while remaining a regular attendee on every other event.

Discord roles in `DISCORD_STAFF_ROLES` set `is_staff` only and do not populate `staff_events`.

## Display names and log privacy

Each user can set an optional `display_name` for public Q&A attribution. Validators in
[`users/validators.py`](https://github.com/PioneersHub/conference-portal/blob/main/users/validators.py)
require at least two visible characters, reject invisible Unicode characters, and require at least
one letter or digit. If blank, the UI falls back to full name, then masked email, then Anonymous.

To protect personal email addresses:

- Log hashing: with `LOG_EMAIL_HASH=True` (the default), auth logs record a keyed SHA-256 HMAC
    (Hash-based Message Authentication Code) via `hash_email()` in
    [`utils/email_utils.py`](https://github.com/PioneersHub/conference-portal/blob/main/utils/email_utils.py)
    instead of clear-text email addresses.
- Public masking: `obfuscate_email()` masks addresses shown in public UI fallbacks (for example
    `j***e@e***e.com`).
- Error tracking: `SENTRY_SEND_DEFAULT_PII` defaults to `False`, so Sentry receives no user
    identifiers, cookies, or request bodies unless explicitly enabled.

## Test users in development

`scripts/dev-setup.sh` creates four local accounts (see [Getting started](index.md)):

| Email               | Login method       | Notes                                       |
| ------------------- | ------------------ | ------------------------------------------- |
| `user1@example.com` | Email code         | Regular attendee. Read the code in Mailpit. |
| `user2@example.com` | Email code         | Regular attendee.                           |
| `mod@example.com`   | Email code         | Event staff in `staff_events`.              |
| `admin@example.com` | Password (`admin`) | Superuser for `/admin/`.                    |

In local development, Mailpit captures every outgoing email at <http://localhost:8025>. Never use
the local `admin`/`admin` credentials or the development secret key in production.

[django-allauth]: https://docs.allauth.org/
