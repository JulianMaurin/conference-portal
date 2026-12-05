"""How base.html loads htmx."""

import pytest
from django.test import Client, override_settings
from django.urls import reverse


@pytest.mark.django_db
@override_settings(DEBUG=True)
def test_htmx_4_loads_without_the_debug_helper(client: Client) -> None:
    """
    The page loads htmx 4 from django-htmx, but not its DEBUG-only helper script.

    That helper stops the swap of every 4xx and 5xx response, so with it the Q&A and rating error
    fragments would show in production but never in development.
    """
    html = client.get(reverse("home")).content.decode()

    assert "django_htmx/htmx-4.min.js" in html
    assert "django-htmx.js" not in html
