"""Tests for the stored Talk.pretalx_code, its unique constraint, and the duplicate merge."""

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from model_bakery import baker

from events.models import Event
from talks.models import Talk, pretalx_code_from_link
from talks.pretalx_code_backfill import (
    backfill_pretalx_codes,
    code_from_link,
    merge_duplicate_talks,
)
from talks.utils import pretalx_code_q


LINK = "https://pretalx.com/pyconde-2026/talk/"


@pytest.mark.parametrize(
    ("link", "code"),
    [
        (f"{LINK}ABC123", "ABC123"),
        (f"{LINK}ABC123/", "ABC123"),
        (f"{LINK}ABC123/?lang=en#top", "ABC123"),
        ("", ""),
        ("https://pretalx.com/", ""),
        (f"{LINK}{'x' * 40}", ""),
        ("https://[::1/talk/ABC123", ""),
        ("https://pretalx.com/pyconde-2026/schedule/", ""),
        ("https://pretalx.com/pyconde-2026/speaker/ABC123/", ""),
        ("https://example.com/open-space", ""),
        ("talk/ABC123", "ABC123"),
        (f"{LINK}ABC123.ics", ""),
        (f"{LINK}", ""),
    ],
    ids=[
        "plain",
        "slash",
        "query-fragment",
        "empty",
        "no-path",
        "too-long",
        "malformed",
        "schedule-page",
        "speaker-page",
        "other-site",
        "relative",
        "file-name",
        "no-code",
    ],
)
def test_only_a_talk_page_link_has_a_code(link: str, code: str) -> None:
    """
    The code is what a Pretalx talk URL ends in; anything else is no code.

    The frozen copy that migration 0042 uses agrees with the model's parser.
    """
    assert pretalx_code_from_link(link) == code
    assert code_from_link(link) == code


@pytest.mark.django_db
def test_hand_made_talks_sharing_a_page_link_are_not_merged() -> None:
    """
    Talks that all link to one non-talk page (a schedule, say) have no code and all survive.

    The merge used to read the last path segment of any link as a code, so such talks looked like
    copies of one submission and all but one were deleted.
    """
    event = baker.make(Event)
    shared = "https://pretalx.com/pyconde-2026/schedule/"
    talks = baker.make(Talk, event=event, pretalx_link=shared, _quantity=3)

    backfill_pretalx_codes(Talk)
    removed = merge_duplicate_talks(Talk, log=lambda _msg: None)

    assert removed == 0
    assert set(Talk.objects.filter(event=event)) == set(talks)


@pytest.mark.django_db
class TestStoredCode:
    """Talk.save keeps the stored code in step with the link."""

    def test_save_fills_in_the_code(self) -> None:
        """Saving a talk stores the code its link ends in."""
        talk = baker.make(Talk, pretalx_link=f"{LINK}ABC123")

        assert Talk.objects.get(pk=talk.pk).pretalx_code == "ABC123"

    def test_a_partial_save_of_the_link_updates_the_code(self) -> None:
        """The importer saves with update_fields; the code must follow the new link."""
        talk = baker.make(Talk, pretalx_link=f"{LINK}ABC123")
        talk.pretalx_link = f"{LINK}XYZ789"
        talk.save(update_fields=["pretalx_link"])

        assert Talk.objects.get(pk=talk.pk).pretalx_code == "XYZ789"

    def test_lookup_ignores_case(self) -> None:
        """A code typed in lowercase still finds the talk, as Pretalx codes are case-blind."""
        talk = baker.make(Talk, pretalx_link=f"{LINK}ABC123")

        assert list(Talk.objects.filter(pretalx_code_q("abc123"))) == [talk]


@pytest.mark.django_db
class TestOneTalkPerCodeAndEvent:
    """The database refuses the duplicates that overlapping imports used to create."""

    def test_a_second_talk_with_the_code_is_refused(self) -> None:
        """Another link with the same code, in another case, is still the same submission."""
        event = baker.make(Event)
        baker.make(Talk, event=event, pretalx_link=f"{LINK}ABC123")

        with pytest.raises(IntegrityError), transaction.atomic():
            baker.make(Talk, event=event, pretalx_link="https://other.example/talk/abc123/")

    def test_the_same_code_in_another_event_is_fine(self) -> None:
        """Codes are unique per Pretalx event only, so another event may reuse one."""
        baker.make(Talk, event=baker.make(Event), pretalx_link=f"{LINK}ABC123")
        baker.make(Talk, event=baker.make(Event), pretalx_link=f"{LINK}ABC123")

        assert Talk.objects.count() == 2  # noqa: PLR2004

    def test_talks_without_a_code_do_not_clash(self) -> None:
        """Talks with no Pretalx link (breaks, socials) are not duplicates of each other."""
        event = baker.make(Event)
        baker.make(Talk, event=event, pretalx_link="")
        baker.make(Talk, event=event, pretalx_link="")

        assert Talk.objects.filter(event=event).count() == 2  # noqa: PLR2004


@pytest.mark.django_db(transaction=True)
def test_the_migration_merges_duplicates_without_losing_attendee_data() -> None:
    """
    The newer copy goes; its saved talks, ratings and questions move to the oldest copy.

    Runs with the constraint removed (migration 0042), as production does before 0043 adds it, using
    the historical models from that migration state so newer columns added by later migrations on
    related apps (like staffing) are not queried against the rolled-back schema.
    """
    executor = MigrationExecutor(connection)
    old_state = executor.migrate([("talks", "0042_talk_pretalx_code")])
    old_apps = old_state.apps
    old_event = old_apps.get_model("events", "Event")
    old_talk = old_apps.get_model("talks", "Talk")
    old_saved = old_apps.get_model("talks", "SavedTalk")
    old_rating = old_apps.get_model("talks", "Rating")
    old_question = old_apps.get_model("talks", "Question")
    old_user = old_apps.get_model("users", "CustomUser")
    try:
        event = old_event.objects.create(name="Merge Event", slug="merge-event")
        keep = old_talk.objects.create(
            event=event,
            title="Keep",
            pretalx_link=f"{LINK}ABC123",
            pretalx_code="ABC123",
        )
        copy = old_talk.objects.create(
            event=event,
            title="Copy",
            pretalx_link="https://old.example/talk/abc123",
            pretalx_code="abc123",
        )
        both = old_user.objects.create(email="both@example.com")
        only_copy = old_user.objects.create(email="copy@example.com")
        old_saved.objects.create(user=both, talk=keep)
        old_saved.objects.create(user=both, talk=copy)
        old_saved.objects.create(user=only_copy, talk=copy)
        old_rating.objects.create(user=only_copy, talk=copy, score=4)
        question = old_question.objects.create(talk=copy, user=only_copy, content="A question")
        messages: list[str] = []

        removed = merge_duplicate_talks(old_talk, log=messages.append)

        assert removed == 1
        assert list(old_talk.objects.filter(event=event)) == [keep]
        assert set(old_saved.objects.values_list("user__email", "talk_id")) == {
            ("both@example.com", keep.pk),
            ("copy@example.com", keep.pk),
        }
        assert old_rating.objects.get().talk_id == keep.pk
        question.refresh_from_db()
        assert question.talk_id == keep.pk
        assert f"kept talk {keep.pk}" in messages[0]
    finally:
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())


@pytest.mark.django_db
def test_backfill_sets_every_code() -> None:
    """A talk whose code column is out of step (as before 0042) gets it from its link."""
    talk = baker.make(Talk, pretalx_link=f"{LINK}ABC123")
    Talk.objects.filter(pk=talk.pk).update(pretalx_code="")

    backfill_pretalx_codes(Talk)

    assert Talk.objects.get(pk=talk.pk).pretalx_code == "ABC123"
