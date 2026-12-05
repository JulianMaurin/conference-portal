"""Property-based tests for ``utils.url``, ``utils.ratelimit``, and ``utils.ical``."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.core.cache import cache
from hypothesis import (
    given,
    strategies as st,
)
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule
from icalendar import Calendar

from utils.ical import CalendarEntry, add_event, new_calendar
from utils.ratelimit import RateLimit, claim, is_rate_limited, refund, seconds_until_reset
from utils.url import (
    add_query_param,
    embeddable_video_url,
    is_vimeo_url,
    is_youtube_url,
    youtube_offset_seconds,
)


# ---------------------------------------------------------------------------
# utils.url
# ---------------------------------------------------------------------------
class TestUrlProperties:
    """Crash-freedom, host-confusion resistance, and offset round-trips for ``utils.url``."""

    @given(st.text(max_size=200))
    def test_parsers_never_raise_on_arbitrary_strings(self, raw: str) -> None:
        """URL classification, embedding, and offset parsing never crash on arbitrary text."""
        assert isinstance(is_youtube_url(raw), bool)
        assert isinstance(is_vimeo_url(raw), bool)
        embed = embeddable_video_url(raw)
        assert isinstance(embed, str)
        offset = youtube_offset_seconds(raw)
        assert offset is None or offset >= 0

    @given(
        st.sampled_from(["javascript:", "data:", "file:", "ftp:", "vbscript:", "blob:"]),
        st.text(max_size=80),
    )
    def test_dangerous_schemes_are_never_video_providers(self, scheme: str, rest: str) -> None:
        """Non-HTTP(S) schemes are never accepted as YouTube or Vimeo links."""
        candidate = f"{scheme}{rest}"
        assert is_youtube_url(candidate) is False
        assert is_vimeo_url(candidate) is False

    @given(
        hours=st.integers(min_value=0, max_value=24),
        minutes=st.integers(min_value=0, max_value=59),
        seconds=st.integers(min_value=0, max_value=59),
    )
    def test_youtube_hms_offset_round_trips(self, hours: int, minutes: int, seconds: int) -> None:
        """Valid XhYmZs YouTube offset strings decode to 3600*h + 60*m + s."""
        raw_offset = f"{hours}h{minutes}m{seconds}s"
        assert youtube_offset_seconds(raw_offset) == hours * 3600 + minutes * 60 + seconds

    @given(
        param=st.text(min_size=1, max_size=15, alphabet=st.sampled_from("abcdef123_")),
        value=st.text(min_size=1, max_size=15, alphabet=st.sampled_from("xyz789")),
    )
    def test_add_query_param_preserves_host_and_existing_params(
        self,
        param: str,
        value: str,
    ) -> None:
        """Adding a query parameter keeps scheme, host, path, and prior parameters."""
        base = "https://example.com/watch?existing=1"
        updated = add_query_param(base, param, value)
        assert updated.startswith("https://example.com/watch?")
        assert "existing=1" in updated
        assert f"{param}={value}" in updated


# ---------------------------------------------------------------------------
# utils.ratelimit stateful model
# ---------------------------------------------------------------------------
class _RateLimitStateMachine(RuleBasedStateMachine):
    """Stateful property test for ``claim``, ``refund``, and ``is_rate_limited``."""

    def __init__(self) -> None:
        super().__init__()
        cache.clear()
        self.rule = RateLimit(limit=3, window_seconds=60)
        self.scope = "hyp_scope"
        self.identity = "user_1"
        self.now = 1_700_000_000
        self.expected_count = 0

    @rule()
    def do_claim(self) -> None:
        """Claiming increments count and succeeds iff new count <= limit."""
        with patch("utils.ratelimit.time.time", return_value=float(self.now)):
            allowed = claim(self.scope, self.identity, self.rule)
        self.expected_count += 1
        assert allowed is (self.expected_count <= self.rule.limit)

    @rule()
    def do_refund(self) -> None:
        """Refunding after a claim lowers the stored count."""
        with patch("utils.ratelimit.time.time", return_value=float(self.now)):
            refund(self.scope, self.identity, self.rule)
        if self.expected_count > 0:
            self.expected_count -= 1

    @rule(delta=st.integers(min_value=1, max_value=120))
    def advance_time(self, delta: int) -> None:
        """Crossing a window boundary resets the active bucket."""
        old_bucket = self.now // self.rule.window_seconds
        self.now += delta
        new_bucket = self.now // self.rule.window_seconds
        if new_bucket != old_bucket:
            self.expected_count = 0

    @invariant()
    def check_limited_and_reset_bounds(self) -> None:
        """``is_rate_limited`` matches the model and reset seconds stay in [1, window]."""
        with patch("utils.ratelimit.time.time", return_value=float(self.now)):
            limited = is_rate_limited(self.scope, self.identity, self.rule)
            remaining = seconds_until_reset(self.rule)
        assert limited is (self.expected_count >= self.rule.limit)
        assert 1 <= remaining <= self.rule.window_seconds


TestRateLimitStateMachine = _RateLimitStateMachine.TestCase


# ---------------------------------------------------------------------------
# utils.ical
# ---------------------------------------------------------------------------
_safe_text = st.text(
    max_size=80,
    alphabet=st.characters(blacklist_categories=["Cs"], blacklist_characters="\x00"),
)


class TestIcalProperties:
    """RFC 5545 serialization round-trip properties for ``utils.ical``."""

    @given(
        summary=_safe_text.filter(lambda s: bool(s.strip())),
        location=_safe_text,
        description=_safe_text,
        start=st.datetimes(
            min_value=datetime(2020, 1, 1),  # noqa: DTZ001
            max_value=datetime(2035, 12, 31),  # noqa: DTZ001
            timezones=st.just(UTC),
        ),
        duration_minutes=st.integers(min_value=5, max_value=240),
    )
    def test_calendar_round_trips_through_icalendar_parser(
        self,
        summary: str,
        location: str,
        description: str,
        start: datetime,
        duration_minutes: int,
    ) -> None:
        """Arbitrary Unicode entries always produce valid RFC 5545 output with UTC times."""
        # Truncate microseconds because RFC 5545 DATE-TIME has second precision.
        clean_start = start.replace(microsecond=0)
        clean_end = clean_start + timedelta(minutes=duration_minutes)

        cal = new_calendar("Hypothesis Calendar")
        add_event(
            cal,
            CalendarEntry(
                uid="talk-1@example.com",
                summary=summary,
                start=clean_start,
                end=clean_end,
                location=location,
                description=description,
            ),
        )
        parsed = Calendar.from_ical(cal.to_ical())
        events = list(parsed.walk("VEVENT"))
        assert len(events) == 1
        vevent = events[0]
        assert vevent.decoded("DTSTART") == clean_start
        assert vevent.decoded("DTEND") == clean_end
