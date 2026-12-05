"""
SVG QR code endpoints for sharing talks and opening live Q&A from room displays.

Both endpoints enforce ``Talk.objects.accessible_to(request.user)`` so hidden-event talks never leak
an SVG to unauthorized visitors (anonymous visitors are sent to log in; non-members get 404),
matching ``TalkDetailView`` and ``talk_ical_view``.
"""

from io import BytesIO

import segno
from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.http import Http404, HttpRequest, HttpResponse
from django.urls import reverse
from django.views.decorators.http import require_safe

from .models import Talk


def _resolve_accessible_talk(request: HttpRequest, pk: int) -> Talk | HttpResponse:
    """Return the accessible Talk for *pk*, redirect anonymous to login, or raise 404."""
    talk = Talk.objects.select_related("event").accessible_to(request.user).filter(pk=pk).first()
    if talk is not None:
        return talk
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path(), str(settings.LOGIN_URL))
    raise Http404


def _svg_qr_response(target_url: str) -> HttpResponse:
    """Render *target_url* as a crisp, self-contained SVG QR code HTTP response."""
    qr = segno.make(target_url, error="m")
    buf = BytesIO()
    qr.save(buf, kind="svg", scale=6, border=2)
    response = HttpResponse(buf.getvalue(), content_type="image/svg+xml")
    response["Cache-Control"] = "private, max-age=3600"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_safe
def talk_qr_view(request: HttpRequest, pk: int) -> HttpResponse:
    """Return an SVG QR code pointing to the talk detail page."""
    resolved = _resolve_accessible_talk(request, pk)
    if isinstance(resolved, HttpResponse):
        return resolved
    target_url = request.build_absolute_uri(reverse("talk_detail", kwargs={"pk": resolved.pk}))
    return _svg_qr_response(target_url)


@require_safe
def talk_questions_qr_view(request: HttpRequest, pk: int) -> HttpResponse:
    """Return an SVG QR code pointing to the talk's Q&A page, or 404 if Q&A is disabled."""
    resolved = _resolve_accessible_talk(request, pk)
    if isinstance(resolved, HttpResponse):
        return resolved
    if not resolved.event.qa_visible:
        raise Http404
    target_url = request.build_absolute_uri(
        reverse("talk_questions", kwargs={"talk_id": resolved.pk}),
    )
    return _svg_qr_response(target_url)
