"""
Conference talk management module for the event talks site.

This module provides unit test for utils.url.
"""

import pytest

from utils.url import (
    add_query_param,
    embeddable_video_url,
    is_vimeo_url,
    is_youtube_url,
    vimeo_embed_url,
    vimeo_event_embed_url,
    youtube_embed_url,
    youtube_video_id,
)


VIDEO_ID = "Z7Xlj2eG8sc"
EMBED_URL = f"https://www.youtube.com/embed/{VIDEO_ID}"
# What the talk page gets: the embed URL with the IFrame API switched on.
PLAYER_URL = f"{EMBED_URL}?enablejsapi=1"

VIMEO_ID = "123456789"
VIMEO_EMBED = f"https://player.vimeo.com/video/{VIMEO_ID}"


class TestURL:
    """TestURL implements unit tests for all utils.url."""

    def test_add_query_param_change_url(self) -> None:
        """Test if add_query_param adds a new query param accordingly."""
        url = "http://abc.com"

        new_url = add_query_param(url, "new_param", "new_value")

        assert "?new_param=new_value" in new_url

        new_url = add_query_param(new_url, "new_param_2", "new_value_2")

        assert "&new_param_2=new_value_2" in new_url


class TestYoutubeVideoId:
    """Verify youtube_video_id reads the ID out of every link shape we receive."""

    @pytest.mark.parametrize(
        "url",
        [
            f"https://youtu.be/{VIDEO_ID}",
            f"http://youtu.be/{VIDEO_ID}",
            f"https://youtu.be/{VIDEO_ID}?enablejsapi=1",
            f"https://youtu.be/{VIDEO_ID}?t=90&si=share-token",
            f"https://www.youtube.com/watch?v={VIDEO_ID}",
            f"https://youtube.com/watch?v={VIDEO_ID}&list=PL123",
            f"https://www.youtube.com/embed/{VIDEO_ID}",
            f"https://www.youtube.com/shorts/{VIDEO_ID}",
            f"https://www.youtube.com/live/{VIDEO_ID}",
            f"https://www.youtube.com/v/{VIDEO_ID}",
            f"https://m.youtube.com/watch?v={VIDEO_ID}",
            f"https://www.youtube-nocookie.com/embed/{VIDEO_ID}",
        ],
        ids=[
            "short",
            "short-http",
            "short-enriched",
            "short-shared",
            "watch",
            "watch-playlist",
            "embed",
            "shorts",
            "live",
            "legacy-v",
            "mobile",
            "nocookie",
        ],
    )
    def test_supported_forms(self, url: str) -> None:
        """Return the video ID for every YouTube URL shape."""
        assert youtube_video_id(url) == VIDEO_ID

    @pytest.mark.parametrize(
        "url",
        [
            "",
            "https://vimeo.com/123456789",
            "https://player.vimeo.com/video/111",
            "https://youtu.be/",
            "https://youtu.be/too-short",
            "https://www.youtube.com/@pyconde",
            "https://youtube.com/watch?v=abc",
            "https://notyoutube.com/watch?v=Z7Xlj2eG8sc",
        ],
        ids=[
            "empty",
            "vimeo",
            "vimeo-player",
            "no-id",
            "malformed-id",
            "channel",
            "short-id",
            "lookalike-host",
        ],
    )
    def test_unsupported_forms(self, url: str) -> None:
        """Return an empty string when there is no YouTube video ID to read."""
        assert youtube_video_id(url) == ""


class TestYoutubeEmbedUrl:
    """Verify youtube_embed_url converts to the one form YouTube lets us frame."""

    @pytest.mark.parametrize(
        "url",
        [
            f"https://youtu.be/{VIDEO_ID}",
            f"https://www.youtube.com/watch?v={VIDEO_ID}",
            f"https://www.youtube.com/shorts/{VIDEO_ID}",
            EMBED_URL,
        ],
        ids=["short", "watch", "shorts", "already-embed"],
    )
    def test_converts_to_embed(self, url: str) -> None:
        """Every recognized form comes out as the embeddable URL."""
        assert youtube_embed_url(url) == PLAYER_URL

    def test_keeps_query_parameters(self) -> None:
        """Carry over parameters the player understands, without doubling enablejsapi."""
        assert youtube_embed_url(f"https://youtu.be/{VIDEO_ID}?enablejsapi=1&cc_load_policy=1") == (
            f"{EMBED_URL}?enablejsapi=1&cc_load_policy=1"
        )

    def test_mobile_link_becomes_the_embed(self) -> None:
        """A link copied on a phone points at m.youtube.com, which refuses to be framed too."""
        assert youtube_embed_url(f"https://m.youtube.com/watch?v={VIDEO_ID}") == PLAYER_URL

    def test_nocookie_embed_stays_on_its_host(self) -> None:
        """Keep a youtube-nocookie.com embed there, since that host was chosen for privacy."""
        assert youtube_embed_url(f"https://www.youtube-nocookie.com/embed/{VIDEO_ID}") == (
            f"https://www.youtube-nocookie.com/embed/{VIDEO_ID}?enablejsapi=1"
        )

    def test_always_enables_the_js_api(self) -> None:
        """
        Switch on the IFrame API even when the stored link lacks it.

        A live stream's link comes from Streaming.video_link and never gets it added at save time,
        and without it YT.Player never reports ready, so "Jump to" did nothing.
        """
        assert youtube_embed_url(f"https://www.youtube.com/live/{VIDEO_ID}") == PLAYER_URL

    def test_translates_the_time_offset(self) -> None:
        """A shared link's ``t`` offset becomes the ``start`` the embedded player reads."""
        assert youtube_embed_url(f"https://youtu.be/{VIDEO_ID}?t=90") == (
            f"{EMBED_URL}?start=90&enablejsapi=1"
        )
        assert (
            youtube_embed_url(f"https://www.youtube.com/watch?v={VIDEO_ID}&t=90s")
            == f"{EMBED_URL}?start=90&enablejsapi=1"
        )

    @pytest.mark.parametrize(
        ("offset", "seconds"),
        [("1m30s", "90"), ("1h2m3s", "3723"), ("2m", "120"), ("0", "0")],
    )
    def test_translates_an_offset_in_minutes(self, offset: str, seconds: str) -> None:
        """YouTube's share button writes longer offsets as 1m30s, not as plain seconds."""
        assert youtube_embed_url(f"https://youtu.be/{VIDEO_ID}?t={offset}") == (
            f"{EMBED_URL}?start={seconds}&enablejsapi=1"
        )

    @pytest.mark.parametrize("offset", ["", "abc", "1x", "m", "1s30", "²", "-5"])
    def test_ignores_an_offset_that_is_not_one(self, offset: str) -> None:
        """A ``t`` that is not a time is dropped rather than passed to the player as ``start``."""
        assert youtube_embed_url(f"https://youtu.be/{VIDEO_ID}?t={offset}") == PLAYER_URL

    @pytest.mark.parametrize(
        "url",
        [
            f"https://www.youtube.com:port/watch?v={VIDEO_ID}",
            f"https://[::1/watch?v={VIDEO_ID}",
            "https://vimeo.com:99999999/123456",
        ],
        ids=["bad-port", "open-bracket", "port-out-of-range"],
    )
    def test_a_malformed_url_is_passed_through(self, url: str) -> None:
        """A link that cannot be parsed is not a video, and must not raise inside a template."""
        assert youtube_video_id(url) == ""
        assert embeddable_video_url(url) == url

    def test_drops_sharing_noise(self) -> None:
        """Leave out parameters that mean nothing to the embedded player."""
        assert youtube_embed_url(f"https://youtu.be/{VIDEO_ID}?si=share-token") == PLAYER_URL

    @pytest.mark.parametrize(
        "url",
        [
            "",
            "https://vimeo.com/123456789",
            "https://player.vimeo.com/video/111",
            "https://www.youtube.com/@pyconde",
        ],
        ids=["empty", "vimeo", "vimeo-player", "channel"],
    )
    def test_passes_other_links_through(self, url: str) -> None:
        """Anything that is not a YouTube video URL is returned untouched."""
        assert youtube_embed_url(url) == url


class TestVimeoEmbedUrl:
    """Verify vimeo_embed_url converts watch pages into player URLs."""

    def test_converts_watch_page(self) -> None:
        """A pasted vimeo.com link becomes the player URL that may be framed."""
        assert vimeo_embed_url(f"https://vimeo.com/{VIMEO_ID}") == VIMEO_EMBED

    def test_ignores_a_trailing_slash(self) -> None:
        """A trailing slash does not turn the link into an unrecognized shape."""
        assert vimeo_embed_url(f"https://vimeo.com/{VIMEO_ID}/") == VIMEO_EMBED

    def test_unlisted_hash_in_the_path(self) -> None:
        """An unlisted video's path hash becomes the ``h`` parameter the player needs."""
        assert vimeo_embed_url(f"https://vimeo.com/{VIMEO_ID}/abc123def") == (
            f"{VIMEO_EMBED}?h=abc123def"
        )

    def test_unlisted_hash_in_the_query(self) -> None:
        """The ``?h=`` form of an unlisted link is carried over as-is."""
        assert vimeo_embed_url(f"https://vimeo.com/{VIMEO_ID}?h=abc123def") == (
            f"{VIMEO_EMBED}?h=abc123def"
        )

    @pytest.mark.parametrize(
        "url",
        [
            "",
            VIMEO_EMBED,
            f"{VIMEO_EMBED}?h=abc123def",
            "https://vimeo.com/pyconde",
            "https://vimeo.com/channels/staffpicks/123456789",
            "https://vimeo.com/event/123456",
            f"https://youtu.be/{VIDEO_ID}",
        ],
        ids=[
            "empty",
            "already-player",
            "already-player-unlisted",
            "user-page",
            "channel",
            "live-event",
            "youtube",
        ],
    )
    def test_passes_other_links_through(self, url: str) -> None:
        """
        Leave alone anything that is not a plain Vimeo video page.

        Channel, showcase, and live-event URLs also hold a number, but not a video ID, so rewriting
        them into a player URL would point the iframe at the wrong thing (or nothing).
        """
        assert vimeo_embed_url(url) == url


class TestEmbeddableVideoUrl:
    """Verify the dispatcher picks the right provider and leaves the rest alone."""

    @pytest.mark.parametrize(
        ("url", "expected"),
        [
            (f"https://youtu.be/{VIDEO_ID}", PLAYER_URL),
            (f"https://www.youtube.com/watch?v={VIDEO_ID}", PLAYER_URL),
            (f"https://vimeo.com/{VIMEO_ID}", VIMEO_EMBED),
            (EMBED_URL, PLAYER_URL),
            (VIMEO_EMBED, VIMEO_EMBED),
            ("https://example.com/talk.mp4", "https://example.com/talk.mp4"),
            ("", ""),
        ],
        ids=[
            "youtube-short",
            "youtube-watch",
            "vimeo",
            "youtube-embed",
            "vimeo-player",
            "other",
            "empty",
        ],
    )
    def test_dispatches_by_provider(self, url: str, expected: str) -> None:
        """Convert YouTube and Vimeo watch URLs, pass everything else through."""
        assert embeddable_video_url(url) == expected


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://vimeo.com/event/6371786/54ef4aee8c",
            "https://vimeo.com/event/6371786/embed/54ef4aee8c",
        ),
        ("https://vimeo.com/event/6371786", "https://vimeo.com/event/6371786/embed"),
        ("https://www.vimeo.com/event/6371786", "https://vimeo.com/event/6371786/embed"),
        # Already embeddable: left as it is.
        (
            "https://vimeo.com/event/6371786/embed/54ef4aee8c",
            "https://vimeo.com/event/6371786/embed/54ef4aee8c",
        ),
        ("https://vimeo.com/event/6371786/embed", "https://vimeo.com/event/6371786/embed"),
        # Not an event ID: left alone rather than rewritten into a link to nothing.
        ("https://vimeo.com/event/latest", "https://vimeo.com/event/latest"),
        # A "hash" that decodes to a path step or a fragment: left alone rather than spliced in.
        (
            "https://vimeo.com/event/6371786/..%2F..%2F1",
            "https://vimeo.com/event/6371786/..%2F..%2F1",
        ),
        ("https://vimeo.com/event/6371786/ab%23cd", "https://vimeo.com/event/6371786/ab%23cd"),
    ],
)
def test_vimeo_event_page_becomes_its_embed(url: str, expected: str) -> None:
    """The event page Vimeo shares refuses to be framed; its embed form does not."""
    assert vimeo_event_embed_url(url) == expected
    assert embeddable_video_url(url) == expected


class TestProviderHosts:
    """The provider of a link is decided by its parsed host, never by a substring of the URL."""

    @pytest.mark.parametrize(
        "url",
        [
            "https://youtube.com/watch?v=x",
            "https://www.youtube.com/embed/x",
            "https://m.youtube.com/watch?v=x",
            "https://youtu.be/x",
            "https://www.youtube-nocookie.com/embed/x",
            "https://WWW.YouTube.com:443/watch?v=x",
        ],
    )
    def test_youtube_hosts(self, url: str) -> None:
        """The provider's own hosts and their subdomains are YouTube."""
        assert is_youtube_url(url)
        assert not is_vimeo_url(url)

    @pytest.mark.parametrize(
        "url",
        ["https://vimeo.com/1", "https://player.vimeo.com/video/1", "https://www.vimeo.com/1"],
    )
    def test_vimeo_hosts(self, url: str) -> None:
        """The provider's own hosts and their subdomains are Vimeo."""
        assert is_vimeo_url(url)
        assert not is_youtube_url(url)

    @pytest.mark.parametrize(
        "url",
        [
            "https://evil.example/youtube.com",
            "https://evil.example/?next=youtu.be",
            "https://notyoutube.com/watch?v=x",
            "https://youtube.com.evil.example/watch?v=x",
            "https://evil.example\\.youtube.com/",
            "https://evil%.youtube.com/",
            "https://evil.example/vimeo.com/1",
            "https://notvimeo.com/1",
            # The right host behind a scheme that is not a web page.
            "javascript://youtube.com/%0A;alert(1)",
            "ftp://vimeo.com/1",
            "http://[::1",
            "not a url",
            "",
        ],
    )
    def test_lookalikes_are_neither(self, url: str) -> None:
        """A provider name in the path, query, or a longer host does not make a provider link."""
        assert not is_youtube_url(url)
        assert not is_vimeo_url(url)
