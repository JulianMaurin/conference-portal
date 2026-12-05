"""Tests for the in-app Speaker Directory and Speaker Detail views."""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING

import pytest
from django.urls import reverse
from model_bakery import baker

from events.models import Event
from talks.models import Room, Speaker, Talk
from users.models import CustomUser
from utils.test_perf import assert_no_n_plus_one


if TYPE_CHECKING:
    from django.test import Client


@pytest.mark.django_db
class TestSpeakerViews:
    """Speaker directory and detail pages scope strictly to accessible talks and avoid N+1."""

    def test_directory_search_and_detail_for_public_event(self, client: Client) -> None:
        """Public speakers appear in directory, support HTMX search, and render their detail."""
        event = Event.objects.create(
            name="Speaker Conf",
            slug="speaker-conf",
            is_active=True,
            visibility=Event.Visibility.PUBLIC,
        )
        room = baker.make(Room, name="Hall 1", event=event)
        alice = baker.make(
            Speaker,
            name="Alice Hopper",
            pronouns="she/her",
            biography="Distributed systems engineer.",
            pretalx_id="ALICE1",
        )
        bob = baker.make(
            Speaker,
            name="Bob Knuth",
            biography="Algorithms author.",
            pretalx_id="BOB1",
        )
        talk = baker.make(
            Talk,
            event=event,
            room=room,
            title="Async Python at Scale",
            start_time=datetime(2026, 4, 15, 10, 0, tzinfo=UTC),
            duration=timedelta(minutes=30),
        )
        talk.speakers.add(alice)
        talk2 = baker.make(
            Talk,
            event=event,
            room=room,
            title="Sorting Tricks",
            start_time=datetime(2026, 4, 15, 11, 0, tzinfo=UTC),
            duration=timedelta(minutes=30),
        )
        talk2.speakers.add(bob)

        resp = client.get(reverse("speaker_list"), {"event": event.pk})
        assert resp.status_code == HTTPStatus.OK
        html = resp.content.decode()
        assert "Alice Hopper" in html
        assert "Bob Knuth" in html

        # HTMX search narrows the grid partial without full page chrome
        search_resp = client.get(
            reverse("speaker_list"),
            {"event": event.pk, "q": "Distributed"},
            HTTP_HX_REQUEST="true",
        )
        assert search_resp.status_code == HTTPStatus.OK
        search_html = search_resp.content.decode()
        assert "<!DOCTYPE html>" not in search_html
        assert "Alice Hopper" in search_html
        assert "Bob Knuth" not in search_html

        # Speaker detail shows bio and talks
        detail_resp = client.get(reverse("speaker_detail", kwargs={"pk": alice.pk}))
        assert detail_resp.status_code == HTTPStatus.OK
        detail_html = detail_resp.content.decode()
        assert "Alice Hopper" in detail_html
        assert "she/her" in detail_html
        assert "Async Python at Scale" in detail_html

        # Talk detail links to internal speaker detail page
        talk_resp = client.get(reverse("talk_detail", kwargs={"pk": talk.pk}))
        assert reverse("speaker_detail", kwargs={"pk": alice.pk}) in talk_resp.content.decode()

    def test_hidden_event_speaker_is_not_exposed(self, client: Client) -> None:
        """Speakers whose only talks belong to hidden events stay invisible to non-members."""
        hidden = Event.objects.create(
            name="Hidden Conf",
            slug="hidden-sp-conf",
            is_active=True,
            visibility=Event.Visibility.HIDDEN,
        )
        secret_speaker = baker.make(Speaker, name="Secret Speaker", pretalx_id="SEC1")
        talk = baker.make(Talk, event=hidden, title="Secret Talk")
        talk.speakers.add(secret_speaker)

        directory = client.get(reverse("speaker_list"), {"event": "all"})
        assert "Secret Speaker" not in directory.content.decode()

        anon_detail = client.get(reverse("speaker_detail", kwargs={"pk": secret_speaker.pk}))
        assert anon_detail.status_code == HTTPStatus.FOUND
        assert "/accounts/login/" in anon_detail.headers["Location"]

        outsider = CustomUser.objects.create_user(email="outsider-sp@example.com")
        client.force_login(outsider)
        assert (
            client.get(reverse("speaker_detail", kwargs={"pk": secret_speaker.pk})).status_code
            == HTTPStatus.NOT_FOUND
        )

    def test_speaker_list_no_n_plus_one(self, client: Client) -> None:
        """Query count on speaker_list stays constant as speaker count grows."""
        event = Event.objects.create(
            name="Perf Conf",
            slug="perf-sp-conf",
            is_active=True,
            visibility=Event.Visibility.PUBLIC,
        )
        room = baker.make(Room, name="Perf Hall", event=event)
        for counter in range(1, 9):
            sp = baker.make(Speaker, name=f"Speaker {counter:03d}", pretalx_id=f"SP{counter}")
            t = baker.make(Talk, event=event, room=room, title=f"Talk {counter}")
            t.speakers.add(sp)

        url = f"{reverse('speaker_list')}?event={event.pk}"
        with assert_no_n_plus_one():
            resp = client.get(url)
        assert resp.status_code == HTTPStatus.OK
