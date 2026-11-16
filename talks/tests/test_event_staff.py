"""
Tests for per-event staff: someone who moderates one event and is a plain attendee at another.

Every test uses the same person, a member of two events and staff for only the first. Each feature
that used to ask "is this user staff?" now has to give them one answer per event.
"""

from datetime import datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING

import pytest
from django.contrib.auth.models import AnonymousUser
from django.urls import reverse
from django.utils import timezone
from model_bakery import baker

from events.models import Event
from talks.models import Room, Talk, is_qa_moderator, user_can_join_qa
from talks.models_qa import Question
from talks.models_rating import Rating
from talks.views_chair import _get_available_chairs
from users.models import CustomUser


if TYPE_CHECKING:
    from django.test import Client
    from pytest_django import Settings


def _morning() -> datetime:
    """Return today at 10:00 so the chair grid's date resolution never straddles midnight."""
    return timezone.now().replace(hour=10, minute=0, second=0, microsecond=0)


@pytest.fixture
def staffed_event() -> Event:
    """Return the event the event-staff user moderates."""
    return Event.objects.create(slug="staffed", name="Staffed", year=2099)


@pytest.fixture
def other_event() -> Event:
    """Return a second event, where the same user is only an attendee."""
    return Event.objects.create(slug="other", name="Other", year=2098)


def _talk(event: Event, title: str) -> Talk:
    """Create a scheduled talk with a room, so it shows up on the chair grid."""
    return baker.make(
        Talk,
        title=title,
        event=event,
        room=baker.make(Room, name=f"{title} room", event=event),
        start_time=_morning(),
        duration=timedelta(minutes=30),
    )


@pytest.fixture
def staffed_talk(staffed_event: Event) -> Talk:
    """Return a talk on the event the user moderates."""
    return _talk(staffed_event, "Staffed talk")


@pytest.fixture
def other_talk(other_event: Event) -> Talk:
    """Return a talk on the event where the user is only an attendee."""
    return _talk(other_event, "Other talk")


@pytest.fixture
def event_staff(staffed_event: Event, other_event: Event) -> CustomUser:
    """Return a member of both events who is staff for the first one only, without staff status."""
    user = baker.make(CustomUser, email="eventstaff@example.com", is_staff=False)
    user.events.add(staffed_event, other_event)
    user.staff_events.add(staffed_event)
    return user


@pytest.fixture
def admin_user() -> CustomUser:
    """Return a superuser, who may assign any moderator as chair."""
    return CustomUser.objects.create_superuser(
        email="admin@example.com",
        password="event-staff-2099!",
    )


def _pending_question(talk: Talk) -> Question:
    """Create a held question by some other attendee, visible only to the talk's moderators."""
    asker = baker.make(CustomUser, email=f"asker-{talk.pk}@example.com")
    asker.events.add(talk.event)
    return baker.make(
        Question,
        talk=talk,
        user=asker,
        content=f"Held question on {talk.title}",
        status=Question.Status.PENDING,
    )


@pytest.mark.django_db
class TestModeratorPredicate:
    """The one rule everything else asks: does this user moderate this event."""

    def test_event_staff_moderates_only_their_event(
        self,
        event_staff: CustomUser,
        staffed_event: Event,
        other_event: Event,
    ) -> None:
        """Staff for one event is a moderator there and nowhere else."""
        assert is_qa_moderator(event_staff, staffed_event) is True
        assert is_qa_moderator(event_staff, other_event) is False

    def test_event_staff_is_not_a_moderator_without_an_event(self, event_staff: CustomUser) -> None:
        """With no event in play, only site-wide moderators count."""
        assert is_qa_moderator(event_staff, None) is False

    def test_staff_status_moderates_every_event(self, other_event: Event) -> None:
        """Staff status stays site-wide, so existing staff accounts keep working unchanged."""
        staff = baker.make(CustomUser, email="staff@example.com", is_staff=True)
        assert is_qa_moderator(staff, other_event) is True
        assert is_qa_moderator(staff, None) is True

    def test_anonymous_moderates_nothing(self, staffed_event: Event) -> None:
        """An anonymous visitor is never a moderator."""
        assert is_qa_moderator(AnonymousUser(), staffed_event) is False

    def test_moderates_any_event(self, event_staff: CustomUser) -> None:
        """Event staff count as moderators for the pages that are not about one event."""
        attendee = baker.make(CustomUser, email="attendee@example.com")
        assert event_staff.moderates_any_event is True
        assert event_staff.is_site_moderator is False
        assert attendee.moderates_any_event is False

    def test_event_staff_may_join_the_qa_of_an_inactive_event(
        self,
        event_staff: CustomUser,
        staffed_event: Event,
    ) -> None:
        """Like site-wide staff, an event's own staff are let in ahead of the attendee checks."""
        staffed_event.is_active = False
        assert user_can_join_qa(event_staff, staffed_event) is True


@pytest.mark.django_db
class TestQuestionModeration:
    """The Q&A queue and its actions follow the per-event role."""

    def test_sees_held_questions_only_on_their_event(
        self,
        client: Client,
        event_staff: CustomUser,
        staffed_talk: Talk,
        other_talk: Talk,
    ) -> None:
        """Held questions show on the staffed event and stay hidden on the other one."""
        staffed_question = _pending_question(staffed_talk)
        other_question = _pending_question(other_talk)
        client.force_login(event_staff)

        staffed = client.get(reverse("talk_questions", kwargs={"talk_id": staffed_talk.pk}))
        other = client.get(reverse("talk_questions", kwargs={"talk_id": other_talk.pk}))

        assert staffed.context["user_can_moderate"] is True
        assert staffed_question.content.encode() in staffed.content
        assert other.context["user_can_moderate"] is False
        assert other_question.content.encode() not in other.content

    def test_can_approve_on_their_event(
        self,
        client: Client,
        event_staff: CustomUser,
        staffed_talk: Talk,
    ) -> None:
        """Approving a held question works on the event they are staff for."""
        question = _pending_question(staffed_talk)
        client.force_login(event_staff)

        response = client.post(reverse("question_approve", kwargs={"question_id": question.pk}))

        assert response.status_code == HTTPStatus.FOUND
        question.refresh_from_db()
        assert question.status == Question.Status.APPROVED

    @pytest.mark.parametrize(
        "url_name",
        ["question_approve", "question_reject", "question_mark_answered"],
    )
    def test_cannot_moderate_another_event(
        self,
        client: Client,
        event_staff: CustomUser,
        other_talk: Talk,
        url_name: str,
    ) -> None:
        """
        Moderating a question of another event is refused, and the question is left untouched.

        A 404 rather than a 403, so the response does not confirm that a held question exists.
        """
        question = _pending_question(other_talk)
        client.force_login(event_staff)

        response = client.post(reverse(url_name, kwargs={"question_id": question.pk}))

        assert response.status_code == HTTPStatus.NOT_FOUND
        question.refresh_from_db()
        assert question.status == Question.Status.PENDING

    def test_cannot_delete_someone_elses_question_on_another_event(
        self,
        client: Client,
        event_staff: CustomUser,
        other_talk: Talk,
    ) -> None:
        """Deleting another attendee's question needs the moderator role on that event."""
        question = _pending_question(other_talk)
        client.force_login(event_staff)

        response = client.post(reverse("question_delete", kwargs={"question_id": question.pk}))

        assert response.status_code == HTTPStatus.FORBIDDEN
        assert Question.objects.filter(pk=question.pk).exists()

    def test_can_delete_a_question_on_their_event(
        self,
        client: Client,
        event_staff: CustomUser,
        staffed_talk: Talk,
    ) -> None:
        """On their own event they can remove a question, like any moderator."""
        question = _pending_question(staffed_talk)
        client.force_login(event_staff)

        client.post(reverse("question_delete", kwargs={"question_id": question.pk}))

        assert not Question.objects.filter(pk=question.pk).exists()

    def test_attendee_gets_a_plain_refusal(self, client: Client, other_talk: Talk) -> None:
        """Someone who moderates nothing is refused before the question is even looked up."""
        attendee = baker.make(CustomUser, email="attendee@example.com")
        attendee.events.add(other_talk.event)
        question = _pending_question(other_talk)
        client.force_login(attendee)

        existing = client.post(reverse("question_approve", kwargs={"question_id": question.pk}))
        missing = client.post(reverse("question_approve", kwargs={"question_id": 999_999}))

        assert existing.status_code == HTTPStatus.FORBIDDEN
        assert missing.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.django_db
class TestTalkDetail:
    """The moderator-only parts of the talk page follow the per-event role."""

    def test_rating_summary_and_chair_only_on_their_event(
        self,
        client: Client,
        event_staff: CustomUser,
        staffed_talk: Talk,
        other_talk: Talk,
    ) -> None:
        """A hidden rating summary is shown to the event's staff, not to staff of another event."""
        Event.objects.update(show_rating_summary=False)
        client.force_login(event_staff)

        staffed = client.get(reverse("talk_detail", kwargs={"pk": staffed_talk.pk}))
        other = client.get(reverse("talk_detail", kwargs={"pk": other_talk.pk}))

        assert staffed.context["show_rating_summary"] is True
        assert staffed.context["user_can_moderate"] is True
        assert other.context["show_rating_summary"] is False
        assert other.context["user_can_moderate"] is False


@pytest.mark.django_db
class TestUpcomingTalks:
    """The upcoming-talks list mixes events, so the rating summary is decided per row."""

    @staticmethod
    def _rated_upcoming_talk(event: Event, title: str) -> Talk:
        """Create a talk starting soon that has one rating, so a summary would have stars."""
        talk = baker.make(
            Talk,
            title=title,
            event=event,
            start_time=timezone.now() + timedelta(hours=1),
            duration=timedelta(minutes=30),
        )
        baker.make(Rating, talk=talk, score=5)
        return talk

    def test_hidden_summary_shows_only_for_the_staffed_event(
        self,
        client: Client,
        settings: Settings,
        event_staff: CustomUser,
        staffed_event: Event,
        other_event: Event,
    ) -> None:
        """
        Being staff for the default event does not reveal another event's hidden ratings.

        The list used to take one answer from the default event and apply it to every row.
        """
        Event.objects.update(show_rating_summary=False)
        settings.DEFAULT_EVENT = staffed_event.slug
        self._rated_upcoming_talk(staffed_event, "Staffed upcoming")
        self._rated_upcoming_talk(other_event, "Other upcoming")
        client.force_login(event_staff)

        response = client.get(reverse("upcoming_talks"))

        shown = {
            talk.title: talk.show_rating_summary for talk in response.context["upcoming_talks"]
        }
        assert shown == {"Staffed upcoming": True, "Other upcoming": False}


@pytest.mark.django_db
class TestChairGrid:
    """The chair grid shows and accepts only the events the user is staff for."""

    def test_grid_lists_only_their_event(
        self,
        client: Client,
        event_staff: CustomUser,
        staffed_event: Event,
        staffed_talk: Talk,
        other_talk: Talk,
    ) -> None:
        """Both the talks and the event picker are limited to the staffed event."""
        client.force_login(event_staff)

        response = client.get(reverse("chair_grid"))

        assert response.status_code == HTTPStatus.OK
        assert [item["talk"] for item in response.context["chair_items"]] == [staffed_talk]
        assert list(response.context["events"]) == [staffed_event]
        assert other_talk.title.encode() not in response.content

    def test_default_event_they_do_not_moderate_is_not_preselected(
        self,
        client: Client,
        settings: Settings,
        event_staff: CustomUser,
        staffed_talk: Talk,
        other_event: Event,
    ) -> None:
        """
        The grid falls back to the cross-event view when the default event is not theirs.

        Otherwise they would open the page onto an empty grid for an event they cannot chair.
        """
        settings.DEFAULT_EVENT = other_event.slug
        client.force_login(event_staff)

        response = client.get(reverse("chair_grid"))

        assert response.context["selected_event"] == ""
        assert [item["talk"] for item in response.context["chair_items"]] == [staffed_talk]

    def test_default_event_they_moderate_is_preselected(
        self,
        client: Client,
        settings: Settings,
        event_staff: CustomUser,
        staffed_event: Event,
    ) -> None:
        """Their own event is still picked by default, as it is for any moderator."""
        settings.DEFAULT_EVENT = staffed_event.slug
        client.force_login(event_staff)

        response = client.get(reverse("chair_grid"))

        assert response.context["selected_event"] == str(staffed_event.pk)

    def test_asking_for_another_event_shows_nothing(
        self,
        client: Client,
        event_staff: CustomUser,
        other_event: Event,
        other_talk: Talk,
    ) -> None:
        """Naming the other event in the URL does not reveal its chair roster."""
        client.force_login(event_staff)

        response = client.get(reverse("chair_grid"), {"event": other_event.pk})

        assert response.context["chair_items"] == []
        assert other_talk.title.encode() not in response.content

    def test_can_claim_a_talk_on_their_event(
        self,
        client: Client,
        event_staff: CustomUser,
        staffed_talk: Talk,
    ) -> None:
        """Volunteering as chair works on the staffed event."""
        client.force_login(event_staff)

        client.post(reverse("toggle_session_chair", kwargs={"talk_id": staffed_talk.pk}))

        staffed_talk.refresh_from_db()
        assert staffed_talk.session_chair == event_staff

    def test_a_chair_role_left_on_another_event_does_not_block(
        self,
        client: Client,
        event_staff: CustomUser,
        staffed_talk: Talk,
        other_talk: Talk,
    ) -> None:
        """
        A talk they still chair on an event they no longer moderate is not a conflict.

        They cannot open or release that talk, so blocking on it would leave them stuck, and the
        message would name a talk outside their events.
        """
        other_talk.session_chair = event_staff
        other_talk.save()
        client.force_login(event_staff)

        response = client.post(
            reverse("toggle_session_chair", kwargs={"talk_id": staffed_talk.pk}),
            follow=True,
        )

        staffed_talk.refresh_from_db()
        assert staffed_talk.session_chair == event_staff
        assert other_talk.title.encode() not in response.content

    def test_cannot_claim_a_talk_on_another_event(
        self,
        client: Client,
        event_staff: CustomUser,
        other_talk: Talk,
    ) -> None:
        """A talk of an event they only attend cannot be chaired."""
        client.force_login(event_staff)

        response = client.post(
            reverse("toggle_session_chair", kwargs={"talk_id": other_talk.pk}),
        )

        assert response.status_code == HTTPStatus.NOT_FOUND
        other_talk.refresh_from_db()
        assert other_talk.session_chair is None

    def test_attendee_cannot_open_the_grid(self, client: Client, staffed_event: Event) -> None:
        """Someone who moderates nothing is still turned away."""
        attendee = baker.make(CustomUser, email="attendee@example.com")
        attendee.events.add(staffed_event)
        client.force_login(attendee)

        assert client.get(reverse("chair_grid")).status_code == HTTPStatus.FORBIDDEN


@pytest.mark.django_db
class TestAdminAssignment:
    """A superuser can assign event staff as chair, but only within their event."""

    def test_event_staff_are_offered_for_their_event_only(
        self,
        admin_user: CustomUser,
        event_staff: CustomUser,
        staffed_event: Event,
        other_event: Event,
    ) -> None:
        """The chair dropdown offers event staff on the staffed event and not on the other one."""
        assert event_staff in _get_available_chairs(admin_user, staffed_event.pk)
        assert event_staff not in _get_available_chairs(admin_user, other_event.pk)
        assert event_staff in _get_available_chairs(admin_user, None)

    def test_admin_can_assign_event_staff_on_their_event(
        self,
        client: Client,
        admin_user: CustomUser,
        event_staff: CustomUser,
        staffed_talk: Talk,
    ) -> None:
        """Assigning event staff to a talk of their event succeeds."""
        client.force_login(admin_user)

        client.post(
            reverse("toggle_session_chair", kwargs={"talk_id": staffed_talk.pk}),
            {"chair_user_id": event_staff.pk},
        )

        staffed_talk.refresh_from_db()
        assert staffed_talk.session_chair == event_staff

    def test_admin_cannot_assign_event_staff_on_another_event(
        self,
        client: Client,
        admin_user: CustomUser,
        event_staff: CustomUser,
        other_talk: Talk,
    ) -> None:
        """
        Assigning them to a talk outside their event is refused with an explanation.

        Not a bare 403: the cross-event grid offers every moderator for every talk, so a superuser
        can get here with an ordinary click.
        """
        client.force_login(admin_user)

        response = client.post(
            reverse("toggle_session_chair", kwargs={"talk_id": other_talk.pk}),
            {"chair_user_id": event_staff.pk},
            follow=True,
        )

        errors = [str(message) for message in response.context["messages"]]
        assert errors == ["eventstaff@example.com is not staff for this talk's event."]
        other_talk.refresh_from_db()
        assert other_talk.session_chair is None

    def test_admin_cannot_assign_a_plain_attendee(
        self,
        client: Client,
        admin_user: CustomUser,
        staffed_talk: Talk,
    ) -> None:
        """Someone who moderates nothing is never in the dropdown, so naming them is forged."""
        attendee = baker.make(CustomUser, email="attendee@example.com")
        attendee.events.add(staffed_talk.event)
        client.force_login(admin_user)

        response = client.post(
            reverse("toggle_session_chair", kwargs={"talk_id": staffed_talk.pk}),
            {"chair_user_id": attendee.pk},
        )

        assert response.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.django_db
class TestChairLinks:
    """The links to the chair grid are offered to event staff too."""

    def test_header_and_profile_link_to_the_grid(
        self,
        client: Client,
        event_staff: CustomUser,
    ) -> None:
        """Event staff find the chair grid in the header and on the profile page."""
        client.force_login(event_staff)

        response = client.get(reverse("user_profile"))

        assert response.content.count(reverse("chair_grid").encode()) == 2  # noqa: PLR2004

    def test_attendee_gets_no_link(self, client: Client) -> None:
        """A plain attendee is not shown a link that would only refuse them."""
        client.force_login(baker.make(CustomUser, email="attendee@example.com"))

        response = client.get(reverse("user_profile"))

        assert reverse("chair_grid").encode() not in response.content
