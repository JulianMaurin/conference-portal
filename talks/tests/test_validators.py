"""Comprehensive tests for talks.validators."""

import pytest
from django.core.exceptions import ValidationError

from talks.validators import validate_video_link


class TestValidateVideoLink:
    """Tests for the validate_video_link function."""

    def test_empty_link_valid(self) -> None:
        """Accept an empty link since video_link is optional."""
        validate_video_link("")  # Should not raise

    def test_youtube_link_valid(self) -> None:
        """Accept a valid YouTube URL."""
        validate_video_link("https://youtube.com/watch?v=abc")

    def test_vimeo_link_valid(self) -> None:
        """Accept a valid Vimeo URL."""
        validate_video_link("https://vimeo.com/12345")

    def test_youtu_be_link_valid(self) -> None:
        """Accept a shortened youtu.be URL."""
        validate_video_link("https://youtu.be/abc")

    def test_invalid_provider(self) -> None:
        """Reject URLs from unsupported video providers."""
        with pytest.raises(ValidationError, match="valid video provider"):
            validate_video_link("https://dailymotion.com/video/123")

    def test_no_domain(self) -> None:
        """Reject a URL with no recognizable domain."""
        with pytest.raises(ValidationError, match="domain"):
            validate_video_link("/just/a/path")

    def test_subdomain_youtube(self) -> None:
        """Accept YouTube URLs served from subdomains like www.youtube.com."""
        validate_video_link("https://www.youtube.com/watch?v=abc")

    def test_explicit_port_valid(self) -> None:
        """Accept a provider URL that spells out its port."""
        validate_video_link("https://www.youtube.com:443/watch?v=abc")

    def test_uppercase_host_valid(self) -> None:
        """Accept a provider URL whose host was typed in capitals."""
        validate_video_link("https://YouTube.com/watch?v=abc")

    def test_provider_as_userinfo_rejected(self) -> None:
        """Reject a URL that only names a provider in its userinfo."""
        with pytest.raises(ValidationError, match="valid video provider"):
            validate_video_link("https://youtube.com@evil.example/watch?v=abc")

    def test_provider_as_prefix_rejected(self) -> None:
        """Reject a look-alike host that merely starts with a provider domain."""
        with pytest.raises(ValidationError, match="valid video provider"):
            validate_video_link("https://youtube.com.evil.example/watch?v=abc")

    def test_unparsable_url(self) -> None:
        """Report an unparsable URL as a validation error, not a raw ValueError."""
        with pytest.raises(ValidationError, match="Invalid URL format"):
            validate_video_link("https://[::1/watch?v=abc")

    @pytest.mark.parametrize(
        "url",
        [
            # Python's urlsplit does not treat a backslash as a path delimiter; a browser does,
            # so it would navigate to evil.example and read the rest as the path.
            "https://evil.example\\.youtube.com/watch",
            # Same disagreement, via a percent.
            "https://evil%.youtube.com/watch",
            # An IPv6 zone id. urlsplit hands back "::1%.youtube.com" with the brackets stripped.
            "https://[::1%.youtube.com]/watch",
        ],
    )
    def test_host_confusion_is_rejected(self, url: str) -> None:
        """
        Reject a host that only ends in a provider domain as far as urlsplit is concerned.

        Each of these parses to a hostname ending in ".youtube.com" while a browser would resolve
        somewhere else, so a plain suffix comparison accepts a URL that plays something other than
        the provider's video.
        """
        with pytest.raises(ValidationError, match="valid video provider"):
            validate_video_link(url)
