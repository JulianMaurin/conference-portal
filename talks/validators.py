"""
Conference talk management module for the event talks site.

This module provides custom validators that are used across the Talks model.
"""

import re
from urllib.parse import urlparse

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from talks.types import VideoProvider


# A plain DNS hostname: dot-separated labels of letters, digits and hyphens. Every provider domain
# looks like this, so anything else is rejected before the suffix comparison below rather than
# being compared as a string.
#
# The point is not tidiness. Python's urlsplit and a browser disagree about where a host ends, and
# every character this excludes is one of the places they disagree. The host urlsplit reports for
# each of these ends in ".youtube.com", so the suffix test below accepts it:
#
#   https://evil.example\.youtube.com/  -> "evil.example\.youtube.com"  (a browser: evil.example)
#   https://evil%.youtube.com/          -> "evil%.youtube.com"          (a browser: evil.example)
#   https://[::1%.youtube.com]/         -> "::1%.youtube.com"           (an IPv6 zone id)
#
# Requiring a hostname to actually look like a hostname settles all three without having to model
# each disagreement.
_DNS_HOSTNAME_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$")


def validate_video_link(video_link: str) -> None:
    """
    Validate video_link field from model.Talks.

    Raises ValidationError if the video link is not from a valid provider.
    """
    if not video_link:
        return

    try:
        # ``hostname``, not ``netloc``: netloc also carries the port and any userinfo, so
        # "https://youtube.com:443/watch?v=x" compared as a whole string matches no provider and
        # was rejected. ``hostname`` is already lowercased by urllib, and it is the part the
        # same-origin comparison below is actually about.
        hostname = urlparse(video_link).hostname or ""
    except ValueError as exc:
        raise ValidationError(
            _("Invalid URL format"),
            code="invalid_url",
        ) from exc

    if not hostname:
        raise ValidationError(
            _("URL must include a domain"),
            code="missing_domain",
        )

    # Check if hostname ends with provider domain or is exact match
    valid_video_provider = bool(_DNS_HOSTNAME_RE.fullmatch(hostname)) and any(
        hostname == provider.value.lower() or hostname.endswith(f".{provider.value.lower()}")
        for provider in VideoProvider
    )

    if not valid_video_provider:
        video_providers_name = ", ".join([x.name for x in VideoProvider])
        raise ValidationError(
            _("URL must be from a valid video provider. Allowed providers: %(providers)s"),
            code="invalid_provider",
            params={"providers": video_providers_name},
        )
