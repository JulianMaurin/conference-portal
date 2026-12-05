"""
In-app Speaker Directory and Speaker Detail views.

Both views derive visibility exclusively from ``Talk.objects.accessible_to(request.user)``, so a
speaker who only appears on a hidden event is never exposed to anonymous visitors or non-members.
"""

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.db.models import Count, Q
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_safe

from events.session import ALL_EVENTS, event_param, events_visible_to, resolve_default_event

from .models import Speaker, Talk
from .utils import wants_htmx_fragment


def _resolve_selected_event_id(request: HttpRequest) -> int | None:
    """Return the selected event id for the speaker directory, or None for all events."""
    choice = event_param(request)
    if isinstance(choice, int):
        return choice
    if choice == ALL_EVENTS:
        return None
    default_event = resolve_default_event(request)
    return default_event.pk if default_event else None


@require_safe
def speaker_list_view(request: HttpRequest) -> HttpResponse:
    """Render a searchable, event-scoped directory of speakers with accessible talks."""
    selected_event_id = _resolve_selected_event_id(request)
    available_events = events_visible_to(request.user)
    query = request.GET.get("q", "").strip()

    accessible_talks = Talk.objects.accessible_to(request.user)
    if selected_event_id is not None:
        accessible_talks = accessible_talks.filter(event_id=selected_event_id)

    speakers_qs = Speaker.objects.filter(talks__in=accessible_talks).distinct()
    if query:
        speakers_qs = speakers_qs.filter(Q(name__icontains=query) | Q(biography__icontains=query))

    speakers = list(
        speakers_qs.annotate(
            accessible_talk_count=Count(
                "talks", filter=Q(talks__in=accessible_talks), distinct=True
            ),
        ).order_by("name"),
    )

    context = {
        "speakers": speakers,
        "events": available_events,
        "selected_event": str(selected_event_id) if selected_event_id else "all",
        "search_query": query,
    }
    template_name = (
        "talks/speaker_list.html#speaker-grid"
        if wants_htmx_fragment(request)
        else "talks/speaker_list.html"
    )
    return render(request, template_name, context)


@require_safe
def speaker_detail_view(request: HttpRequest, pk: int) -> HttpResponse:
    """Render a speaker's profile and all of their talks accessible to the viewer."""
    accessible_talks = list(
        Talk.objects.accessible_to(request.user)
        .filter(speakers__pk=pk)
        .select_related("room", "event")
        .prefetch_related("speakers")
        .order_by("start_time"),
    )
    if not accessible_talks:
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), str(settings.LOGIN_URL))
        raise Http404

    speaker = get_object_or_404(Speaker, pk=pk)
    return render(
        request,
        "talks/speaker_detail.html",
        {"speaker": speaker, "talks": accessible_talks},
    )
