"""Public views for event-level metadata such as the dynamic web app manifest."""

from typing import TYPE_CHECKING, Any

from django.contrib.auth.decorators import login_not_required
from django.contrib.staticfiles.storage import staticfiles_storage
from django.http import JsonResponse
from django.views.decorators.http import require_safe

from event_talks.context_processors import branding, static_file_exists


if TYPE_CHECKING:
    from django.http import HttpRequest, HttpResponse


def _manifest_icons(ctx: dict[str, Any]) -> list[dict[str, str]]:
    """Build manifest icon entries from uploaded media icons or verified static icons."""
    media_icons: dict[str, str] = ctx.get("brand_media_icons") or {}
    if "icon_192" in media_icons and "icon_512" in media_icons:
        return [
            {"src": media_icons["icon_192"], "sizes": "192x192", "type": "image/png"},
            {"src": media_icons["icon_512"], "sizes": "512x512", "type": "image/png"},
        ]

    subdir: str = ctx.get("brand_assets_subdir") or ""
    if not subdir:
        return []

    icons: list[dict[str, str]] = []
    for size in (192, 512):
        path = f"images/{subdir}/android-chrome-{size}x{size}.png"
        if static_file_exists(path):
            icons.append(
                {
                    "src": staticfiles_storage.url(path),
                    "sizes": f"{size}x{size}",
                    "type": "image/png",
                },
            )
    return icons


@login_not_required
@require_safe
def site_webmanifest(request: HttpRequest) -> HttpResponse:
    """Serve a per-event Web App Manifest with valid icon URLs and theme color."""
    ctx = branding(request)
    event_name: str = ctx["brand_event_name"]
    title: str = ctx["brand_title"]
    payload: dict[str, Any] = {
        "name": title,
        "short_name": event_name or title,
        "start_url": "/",
        "display": "standalone",
        "theme_color": ctx["brand_theme_color"],
        "background_color": "#ffffff",
        "icons": _manifest_icons(ctx),
    }
    return JsonResponse(payload, content_type="application/manifest+json")
