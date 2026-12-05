"""
Conference talk management module for the event talks site.

This module provides custom validators that are used across the Talks model.
"""

from urllib.parse import urlparse

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from talks.types import VideoProvider
from utils.url import VIDEO_DOMAINS, WEB_SCHEMES, is_on_domain


def validate_video_link(video_link: str) -> None:
    """
    Validate video_link field from model.Talks.

    Raises ValidationError if the video link is not an http(s) link to a valid provider. The domains
    are the ones ``utils.url`` recognizes as YouTube or Vimeo, so a link the site can play (a
    youtube-nocookie.com embed, say) is never refused here.
    """
    if not video_link:
        return

    try:
        parsed = urlparse(video_link)
        # ``hostname``, not ``netloc``: netloc also carries the port and any userinfo, so
        # "https://youtube.com:443/watch?v=x" compared as a whole string matches no provider.
        hostname = parsed.hostname or ""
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

    # is_on_domain checks the scheme too, but a wrong scheme deserves its own message.
    if parsed.scheme.lower() not in WEB_SCHEMES:
        raise ValidationError(
            _("Invalid URL format"),
            code="invalid_url",
        )

    if not is_on_domain(video_link, VIDEO_DOMAINS):
        video_providers_name = ", ".join([x.name for x in VideoProvider])
        raise ValidationError(
            _("URL must be from a valid video provider. Allowed providers: %(providers)s"),
            code="invalid_provider",
            params={"providers": video_providers_name},
        )
