"""Tests for private per-talk attendee notes and Markdown export."""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING

import pytest
from django.urls import reverse
from model_bakery import baker

from events.models import Event
from talks.models import Room, Talk, TalkNote
from users.models import CustomUser


if TYPE_CHECKING:
    from django.test import Client


@pytest.mark.django_db
class TestTalkNotes:
    """Private notes are isolated per user, editable via HTMX, and exportable as Markdown."""

    def test_save_update_clear_privacy_and_markdown_export(self, client: Client) -> None:
        """A user can save, update, export, and clear notes; other users never see them."""
        event = Event.objects.create(
            name="Notes Conf",
            slug="notes-conf",
            is_active=True,
            visibility=Event.Visibility.PUBLIC,
        )
        room = baker.make(Room, name="Room 1", event=event)
        talk = baker.make(
            Talk,
            event=event,
            room=room,
            title="Async Testing",
            start_time=datetime(2026, 4, 15, 10, 0, tzinfo=UTC),
            duration=timedelta(minutes=30),
        )
        alice = CustomUser.objects.create_user(email="alice-note@example.com")
        bob = CustomUser.objects.create_user(email="bob-note@example.com")
        alice.events.add(event)
        bob.events.add(event)

        client.force_login(alice)
        # Empty export works cleanly
        empty_export = client.get(reverse("export_notes_markdown"))
        assert empty_export.status_code == HTTPStatus.OK
        assert "No notes saved yet" in empty_export.content.decode()

        # Save via HTMX
        save_url = reverse("save_talk_note", kwargs={"talk_id": talk.pk})
        resp = client.post(
            save_url,
            {"content": "- Use `pytest-anyio`\n- Check timeouts"},
            HTTP_HX_REQUEST="true",
        )
        assert resp.status_code == HTTPStatus.OK
        assert "Note saved." in resp.content.decode()
        note = TalkNote.objects.get(user=alice, talk=talk)
        assert "pytest-anyio" in note.content
        assert str(note) == f"Note by {alice} on {talk}"

        # Markdown export includes talk title, metadata, and note content
        md_resp = client.get(reverse("export_notes_markdown"), {"event": event.pk})
        assert md_resp.status_code == HTTPStatus.OK
        assert md_resp["Content-Type"].startswith("text/markdown")
        assert "conference-notes.md" in md_resp["Content-Disposition"]
        md = md_resp.content.decode()
        assert "## Async Testing" in md
        assert "Use `pytest-anyio`" in md

        # Bob sees neither Alice's note on the detail page nor in his export
        client.force_login(bob)
        bob_detail = client.get(reverse("talk_detail", kwargs={"pk": talk.pk}))
        assert "pytest-anyio" not in bob_detail.content.decode()
        bob_export = client.get(reverse("export_notes_markdown"))
        assert "pytest-anyio" not in bob_export.content.decode()

        # Clearing content deletes the note row
        client.force_login(alice)
        plain_resp = client.post(save_url, {"content": "   "})
        assert plain_resp.status_code == HTTPStatus.FOUND
        assert not TalkNote.objects.filter(user=alice, talk=talk).exists()

    def test_inaccessible_event_talk_rejects_note_creation(self, client: Client) -> None:
        """Users cannot attach private notes to talks in hidden events they cannot access."""
        hidden = Event.objects.create(
            name="Private Notes Conf",
            slug="private-notes-conf",
            is_active=True,
            visibility=Event.Visibility.HIDDEN,
        )
        talk = baker.make(Talk, event=hidden, title="Secret Session")
        outsider = CustomUser.objects.create_user(email="outsider-note@example.com")
        client.force_login(outsider)

        resp = client.post(
            reverse("save_talk_note", kwargs={"talk_id": talk.pk}),
            {"content": "Trying to attach a note"},
        )
        assert resp.status_code == HTTPStatus.NOT_FOUND
        assert not TalkNote.objects.filter(user=outsider, talk=talk).exists()
