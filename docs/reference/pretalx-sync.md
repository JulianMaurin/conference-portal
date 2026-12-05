---
icon: lucide/refresh-cw
---

# Pretalx sync

How the project imports talks from Pretalx, when it touches the live data, and how admins review
changes before they go live. The implementation lives under
[`talks/management/commands/_pretalx/`](https://github.com/PioneersHub/conference-portal/blob/main/talks/management/commands/_pretalx);
this page is the operator's manual. For the bare flag reference of the command itself, see
[Management commands](management-commands.md#import_pretalx_talks).

## TL;DR

- `manage.py import_pretalx_talks` is the workhorse. It is idempotent: an unchanged Pretalx event is
    a no-op on the second run (no DB writes, no fresh social cards, just an "unchanged" count in the
    report).
- `--detect-only` lets the importer run periodically and record diffs without applying them. Admins
    triage them at `/admin/talks/pendingpretalxchange/` and click **Apply selected** when ready.
- The "Check Pretalx now" object-tool button in that admin page re-runs the detect-only importer for
    `DEFAULT_EVENT` so admins do not need shell access.
- A plain-text email digest goes to `PRETALX_DIGEST_RECIPIENTS` (or the admin list) at the end of
    any detect run that found at least one pending change not emailed before.
- A local talk whose submission Pretalx no longer returns is never deleted automatically: the run
    logs a warning and records it for review (see [Vanished talks](#vanished-talks)).

## Modes

`import_pretalx_talks` runs in one of these modes depending on the flags you pass:

| Flag             | What changes happens to the DB                                    |
| ---------------- | ----------------------------------------------------------------- |
| _(default)_      | Full mutation: create/update/delete Talks, Speakers, Rooms        |
| `--dry-run`      | Nothing, just logs what would happen                              |
| `--detect-only`  | Writes `PendingPretalxChange` rows only; live data untouched      |
| `--no-update`    | Skips updates to existing rows; still creates new ones            |
| `--skip-images`  | Skips talk-image (social-card) generation                         |
| `--force-images` | Regenerates every existing talk's image (see "Image regen" below) |

`--detect-only` and the mutation modes are mutually exclusive in spirit (the former records intent,
the latter applies it). `--skip-images` wins when combined with `--force-images`.

Other flags (`--event-slug`, `--event-name`, `--pretalx-event-url`, `--api-token`, `--max-retries`,
`--no-avatars`, `--use-cache`, `--image-format`) are covered in
[Management commands](management-commands.md#import_pretalx_talks) and via `--help`.

## Change detection

A submission maps to the local `Talk` of the same event whose `pretalx_link` ends in the submission
code (the last path segment, as in `.../talk/ABC123`). The rest of the URL does not matter, so a
switch from http to https, a custom domain, or a different `--pretalx-event-url` updates the
existing talks instead of creating every talk again. The stored `pretalx_link` is then rewritten to
the new URL like any other changed field (in `--detect-only` mode it shows up as a `pretalx_link`
diff to apply).

If an earlier URL change already left two talks with the same code in one event, the talk whose link
is exactly the current one is synced (otherwise the oldest), and the run logs a warning naming both
so an admin can delete the stale copy.

The importer compares each Pretalx submission against the local `Talk` it maps to:

- If every field already matches, the row is reported as **unchanged**. Nothing is written,
    `updated_at` does not bump, and the social card is not regenerated.
- If at least one field or speaker association differs, the row is reported as **updated**. Only the
    fields that actually differ are written (`save(update_fields=...)`), so manual local edits to
    other fields survive.

The end-of-run report breaks down counts:
`... created, ... updated, ... unchanged, ... detected, ... deleted, ... skipped, ... failed, ... total`.

An error inside one submission only counts it as failed, and the run goes on. A failed fetch (a
wrong token, or Pretalx is down) or an unexpected error stops the run. The command then logs the
error and exits with a non-zero status. A cron monitor then sees the failure, and the "Check Pretalx
now" button shows the error.

### Vanished talks

Pretalx normally keeps a withdrawn or rejected talk and only changes its state, which the importer
handles as a delete (see the modes above). A submission that is missing from the API response
altogether is unusual: someone deleted it on Pretalx, or it moved to another event. The importer
never deletes or hides such a talk by itself. At the end of each run it compares the event's local
talks that have a `pretalx_link` with the codes Pretalx returned, and for each talk that is missing:

- logs a warning naming the talk and its code;
- records a `vanished` pending change (except under `--dry-run`), in direct mode as well as in
    `--detect-only` mode, so it shows up in the admin queue and in the
    [email digest](#email-digest).

A `vanished` row cannot be applied (the admin action reports an error for it). Look at the talk,
edit, hide, or delete it by hand if needed, then dismiss the row. If the submission comes back on
Pretalx, the next run closes the row by itself.

The check only runs when the run certainly saw the whole event, so it never flags talks by mistake:

- it is skipped when the submissions came from the `--use-cache` dev cache instead of a live fetch;
- it is skipped when Pretalx returned no submissions at all (more likely a token or URL problem than
    every talk deleted at once);
- a submission the client could not parse still counts as present, and if one of them had no
    readable code the whole check is skipped for that run.

## Rooms (event-scoped, matched by Pretalx id)

Rooms belong to an event: the same physical room reused across events is a separate `Room` row per
event (`Room.event`, `on_delete=PROTECT`). Room names are unique **per event**, not globally.

The importer matches a submission's room by the stable Pretalx room id (`slot.room.id`, stored on
`Room.pretalx_id`), falling back to `(event, name)` for legacy rows that predate id-keying. This is
what makes renames safe:

- **Renamed on Pretalx** (same id, new name): the existing `Room` is **renamed in place**, so its
    streamings, `slido_link`, `capacity`, and all `Talk` FKs stay attached. No orphan row is left
    behind. (Before id-keying, a rename created a brand-new room and stranded the old one's
    streamings and config.)
- **Legacy room matched by name**: its `pretalx_id` is **stamped** on the first sync, converting it
    to an id-keyed row so future renames are handled in place.
- **New room**: created under the event.
- A name match whose stored id differs from the incoming id is logged and left alone (two distinct
    Pretalx rooms never overwrite each other's id).

In `--detect-only` mode the Room table is never written: a pending rename is recorded as a
reviewable `room` field diff (carrying `new_pretalx_id`) and the actual rename happens only when the
change is applied. A **pure rename** (the room a talk already sits in was renamed, with no other
change) is detected explicitly so it still shows up for review instead of silently applying only on
a direct sync.

`Room.event` is **required** (NOT NULL): every room belongs to exactly one event. The importer
always sets it, and `generate_fake_talks` uses a synthetic `fake-event` when no `--event-slug` is
given rather than producing event-less rooms. `PROTECT` blocks deleting an event that still has
rooms.

`Talk.event` is also **required**, and a talk's room must belong to the talk's own event:
`Talk.clean()` rejects a cross-event room, and the admin scopes the room dropdown to the talk's
event on the change form. The importer and `generate_fake_talks` always pair a talk and its room
within one event by construction.

### Migrating an existing database

!!! warning "Order matters, and back up first"

    The change ships as a chain of migrations that must run in order (the `Room.event` column is
    nullable only during the backfill window). On a production database, snapshot the DB before applying
    migration `0025`, and verify no `Room.event IS NULL` rows remain before `0027` runs.

1. `0024_room_event_pretalx_id`: additive, adds nullable `event` + `pretalx_id` (zero-downtime).
2. `0025_backfill_room_event`: assigns each existing room its event from its talks (a room with no
    talks falls back to the newest event; a room whose talks span multiple events aborts the
    migration loudly rather than guessing, since rooms are expected to be per-event).
3. `0026_room_event_scoped_constraints`: drops the global unique on `name` and adds the per-event
    `(event, name)` and partial `(event, pretalx_id)` constraints.
4. `0027_room_event_required`: tightens `Room.event` to NOT NULL once the backfill has populated
    every row.
5. `0028_backfill_talk_event`: assigns each event-less talk its room's event (or the newest event
    when it has no room), then `0029_talk_event_required` tightens `Talk.event` to NOT NULL.

`pretalx_id` for existing rooms is **not** backfilled by a migration (there is nothing local to map
from); it is stamped lazily on the next real sync via the `(event, name)` fallback.

## Image (social card) regeneration

For an existing talk, the social-card image is regenerated when **any** of these is true (and
`--skip-images` is not set):

1. The talk's data or speaker set changed (the normal "updated" path).
2. `--force-images` was passed.
3. A still-attached speaker's name or avatar changed earlier in the same run. The bulk-upsert step
    returns the set of changed speaker IDs and the per-talk loop checks for overlap.
4. The current image file is missing, _or_ a social-card template PNG for the event was touched
    after the image's mtime. Useful when you swap a template on disk: the next import re-renders
    affected cards automatically.

New talks always get an image (unless `--skip-images` is set).

A talk whose image is locked (`image_locked`, "Keep this image" in the talk admin) is never
regenerated, not even with `--force-images`. Uploading an image in the admin sets the lock, so a
hand-picked image survives the next import. Clear the lock to let the importer build cards again. A
regenerated card replaces the previous card file instead of adding a new one next to it.

## Detect-and-review workflow

`--detect-only` is the safe periodic-check mode. The importer runs the same diff logic but writes
the result to `PendingPretalxChange` rows instead of mutating the live `Talk` / `Speaker` / `Room`
graph.

Neither `--detect-only` nor `--dry-run` generates a social card, so neither downloads speaker
avatars either: the prefetch that warms `MEDIA_ROOT/avatars/` is skipped in both. The next real
import warms it instead. This keeps the "Check Pretalx now" button, which runs detect-only inside a
web request, from adding one outbound download per speaker to a page load.

```mermaid
flowchart LR
    A[Pretalx API] -->|import_pretalx_talks --detect-only| B[PendingPretalxChange rows]
    B --> C{Admin reviews queue}
    C -->|Apply selected| D[Live Talks / Speakers / Rooms]
    C -->|Dismiss selected| E[Closed: audit trail]
    B -->|at least one new row| F[Email digest]
```

### Pending change model

Each row carries:

- `event`, `pretalx_code`, `kind` (`create` / `update` / `delete` / `vanished`, see
    [Vanished talks](#vanished-talks)).
- `talk` FK (`null` for `create`, set to `null` on `delete`).
- `field_diffs` - `{field: {"old": ..., "new": ...}}` for update.
- `speaker_diffs` - `{"added": [...], "removed": [...], "updated": [...]}`. "updated" lists the
    speakers on both sides whose name, biography, or avatar changed, with the old and new values.
    Applying the row writes the new profile, as a direct import does on every run.
- `pretalx_payload` - a snapshot rich enough to apply later without going back to Pretalx.
- `first_detected_at`, `last_detected_at`, `applied_at`, `applied_by`, `dismissed_at`,
    `dismissed_by`.
- `dismissed_by_admin` - an admin dismissed the row, as opposed to the importer closing it. It stays
    set when that admin's account is deleted and `dismissed_by` goes back to `null`.
- `notified_at` - when the row last went out in a digest email (`null` = not emailed yet).
- `resynced_at` - when a later run found the talk matching Pretalx again after an admin dismissed
    the row (`null` = not seen in sync since).

A partial-unique constraint enforces at most one **open** (neither applied nor dismissed) row per
`(event, pretalx_code)`. Re-running detect for an unchanged diff is idempotent: it refreshes the
same row instead of creating a duplicate. After a row is applied, a fresh detection opens a new row.

An admin dismissal silences the diff that the admin saw. If the next run detects the same diff (same
kind, fields, and speakers), it opens no new row and sends no email. A different diff opens a new
row. If a run finds the talk back in sync, it sets `resynced_at` on the dismissed row. After that,
the same diff opens a new row and alerts again, because it is a new event.

A later run can make an open row obsolete. For example, a direct import created the talk, or a
withdrawn talk came back. If the local talk then matches Pretalx, the run dismisses the open row
with no user in `dismissed_by`. Otherwise, applying the row deletes a live talk or creates a
duplicate. The row stays in the table, so the list still shows what was detected. A dry run,
`--no-update`, and a fresh detection keep the row open.

### Admin UI

`/admin/talks/pendingpretalxchange/` shows the queue with status, kind, event filters, and a
one-line summary per row. Actions:

- **Apply selected pending Pretalx changes** - runs `apply_change` for each pending row in the
    selection. Updates only touch fields recorded in `field_diffs`, so manual local edits to other
    fields are preserved. Wrapped in a transaction. A `create` row for a talk that the event already
    has is refused with an error for that row. The row stays open, and the admin can dismiss it.
- **Dismiss selected pending Pretalx changes** - flips `dismissed_at`.
- **Check Pretalx now** (object-tool button at the top of the list) - synchronously re-runs
    `import_pretalx_talks --detect-only` for `settings.DEFAULT_EVENT`.

!!! note "The browser blocks during 'Check Pretalx now'"

    The request takes 10-30 s for a 500-talk event. The browser is intentionally blocked because there
    is no worker process to hand the job off to. Once it returns, the page reloads and any new or
    refreshed rows are visible at the top of the list.

Closed (applied or dismissed) rows stay in the table as an audit trail and are filtered by the
**status** sidebar.

### Email digest

At the end of a `--detect-only` run (or of a direct run that recorded a vanished talk), the importer
sends a single plain-text email to the configured recipients, but only when the run found at least
one pending change that has not been emailed before. The body lists every pending row the run saw,
with its summary (`.summarize()`), marks the new ones with `[NEW]`, and ends with an admin URL.

Each row remembers when it was emailed (`notified_at`). A cron job that runs every 10 minutes
therefore sends one email when a change first appears, not one per run while it waits for triage. If
Pretalx changes the same submission again and the diff (kind, fields, or speakers) is now different,
the row counts as new again and goes out in the next digest. A failed send leaves the rows unmarked,
so the next run tries again.

`PRETALX_DIGEST_RECIPIENTS` controls who gets it:

- **unset / empty value** - fall back to Django's `ADMINS` list (built from `ADMIN_NAMES` and
    `ADMIN_EMAILS`). This is what ships out of the box.
- **comma-separated list of addresses** - send to exactly those.
- **`-` (single dash)** - disable the digest entirely. Useful when you want admins configured but do
    not want this particular email.

The send uses `django.core.mail.send_mail`, which routes through whatever email backend is
configured (django-anymail/Mailgun in production, the console or Mailpit backend in dev).

## Scheduling periodic checks

Cron or a systemd timer is the recommended driver. Detect-only is short and synchronous; it never
holds a long-running connection open.

=== "Cron"

    Sample crontab entry (every 10 minutes):

    ```cron
    */10 * * * * cd /srv/conference-portal && /srv/conference-portal/.venv/bin/python manage.py \
        import_pretalx_talks --detect-only --event-slug=pyconde-pydata-2026 >> logs/detect.log 2>&1
    ```

    Tips:

    - Use the venv's `python`, not the system `python`, so the cron job picks up the project's deps
        without needing `source`.
    - Redirect stdout and stderr to a log file under `logs/` so failed runs are greppable.
    - Combine with logrotate as you would for any other Django log.

=== "systemd timer"

    `/etc/systemd/system/pretalx-detect.timer` is the equivalent if you prefer systemd. The unit file
    just calls the same `manage.py` invocation as the cron entry above.

If you ever decide to graduate from manual review to auto-apply, add a second cron entry that runs
the importer without `--detect-only` on a slower cadence. The two cron entries can coexist: the
detect job populates the audit table; the apply job is the source of truth for the live data.

## Configuration reference

Settings the sync feature reads (also in
[`django-vars.env`](https://github.com/PioneersHub/conference-portal/blob/main/django-vars.env)):

- `PRETALX_API_TOKEN` - API token for the Pretalx instance. Required.
- `DEFAULT_EVENT` - event slug used by the admin "Check Pretalx now" button and as the fallback when
    `--event-slug` is omitted on the CLI.
- `PRETALX_DIGEST_RECIPIENTS` - see [Email digest](#email-digest). Defaults to falling back to the
    admin list.
- `ADMIN_NAMES` / `ADMIN_EMAILS` - the classic Django admin list (combined into `ADMINS`); reused as
    the digest fallback recipient list.
- `PICKLE_PRETALX_TALKS` - default for `--use-cache`. Caches fetched submissions on disk for faster
    repeated local runs. Development only.

## Architecture pointers

The importer is split into small modules under
[`talks/management/commands/_pretalx/`](https://github.com/PioneersHub/conference-portal/blob/main/talks/management/commands/_pretalx):

| Module              | Responsibility                                                   |
| ------------------- | ---------------------------------------------------------------- |
| `client.py`         | `PretalxClient` (httpx2), throttling, setup + fetch with retry   |
| `pretalx_models.py` | Typed Pydantic models for the Pretalx API responses we read      |
| `context.py`        | `ImportContext`, the frozen dataclass passed everywhere          |
| `events.py`         | Resolve / create the `Event`, sync its name from the API         |
| `mixins.py`         | The `Command` plumbing: per-submission loop, mode banners        |
| `submission.py`     | Flatten / normalize a Pretalx `Submission` into `SubmissionData` |
| `rooms.py`          | Room get-or-create + bulk upsert                                 |
| `speakers.py`       | Speaker get-or-create + bulk upsert (returns visual-change set)  |
| `talks.py`          | `create_talk`, `update_talk` + change detection (`_diff_*`)      |
| `images.py`         | Social-card generation, template-mtime helpers                   |
| `lock.py`           | Advisory cache/DB lock preventing concurrent syncs for an event  |
| `avatars.py`        | Avatar prefetch / disk cache                                     |
| `pending.py`        | Detect-only: build diff, upsert `PendingPretalxChange` rows      |
| `apply.py`          | Apply a pending row back onto a live `Talk`                      |
| `digest.py`         | Build and send the summary email                                 |
| `types.py`          | Shared verbosity levels and typed sync result structures         |
| `vanished.py`       | Find local talks whose submission Pretalx no longer returns      |
| `validation.py`     | Input validation helpers for fetched submission data             |

The admin glue is in
[`talks/admin_pretalx.py`](https://github.com/PioneersHub/conference-portal/blob/main/talks/admin_pretalx.py)
(bulk actions, "Check Pretalx now" view) and the change-list template at
[`templates/admin/talks/pendingpretalxchange/change_list.html`](https://github.com/PioneersHub/conference-portal/blob/main/templates/admin/talks/pendingpretalxchange/change_list.html).
