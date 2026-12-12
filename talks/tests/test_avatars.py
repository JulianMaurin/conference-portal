"""Tests for the speaker-avatar download: size cap, address checks, and redirects."""

import asyncio
import ipaddress
import socket
from typing import TYPE_CHECKING, Any

import httpx2
import pytest

from talks.management.commands._pretalx import avatars


if TYPE_CHECKING:
    import httpx2_respx


pytestmark = pytest.mark.respx(assert_all_called=False)

_URL = "https://cdn.example.com/avatar.png"
_CDN_URL = "https://media.example.com/avatar.png"
_INTERNAL_URL = "https://intranet.example.com/avatar.png"
# Fake DNS, so the tests neither depend on the network nor on what example.com resolves to today.
_FAKE_DNS = {
    "cdn.example.com": "93.184.215.14",
    "media.example.com": "93.184.215.15",
    "intranet.example.com": "10.0.0.5",
}


def _fake_getaddrinfo(host: str, *_args: Any, **_kwargs: Any) -> list[tuple[Any, ...]]:
    """Resolve IP literals to themselves and the names above to their fixed address."""
    try:
        address = str(ipaddress.ip_address(host))
    except ValueError:
        if host not in _FAKE_DNS:
            msg = f"unknown host {host}"
            raise OSError(msg) from None
        address = _FAKE_DNS[host]
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))]


@pytest.fixture(autouse=True)
def _fake_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Route every lookup in this module, sync and through the event loop, to the fake DNS."""
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)


def test_download_returns_bytes_within_cap(respx_mock: httpx2_respx.Router) -> None:
    """A normally-sized image is downloaded and returned."""
    respx_mock.get(_URL).respond(200, content=b"tiny-image-bytes")
    assert avatars.download_avatar_bytes_sync(_URL) == b"tiny-image-bytes"


def test_download_rejects_oversized_body(
    respx_mock: httpx2_respx.Router,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A body larger than the cap is rejected (returns None) instead of being buffered."""
    monkeypatch.setattr(avatars, "_MAX_AVATAR_BYTES", 4)
    respx_mock.get(_URL).respond(200, content=b"way-too-large")
    assert avatars.download_avatar_bytes_sync(_URL) is None


def test_download_returns_none_on_http_error(respx_mock: httpx2_respx.Router) -> None:
    """A non-2xx response yields None rather than raising."""
    respx_mock.get(_URL).respond(404)
    assert avatars.download_avatar_bytes_sync(_URL) is None


@pytest.mark.parametrize(
    "unsafe_url",
    [
        "http://127.0.0.1/avatar.png",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/internal.png",
        "http://[::1]/avatar.png",
        "http://localhost/avatar.png",
        "file:///etc/passwd",
        "ftp://cdn.example.com/avatar.png",
        # Multicast and NAT64 count as global in Python, but neither reaches a public web server.
        "http://224.0.0.1/avatar.png",
        "http://[ff0e::1]/avatar.png",
        "http://[64:ff9b::127.0.0.1]/avatar.png",
        "http://[64:ff9b::a9fe:a9fe]/latest/meta-data/",
        # Not in the fake DNS, so the lookup fails: there is nothing to check, so it is refused.
        "http://unknown.example.com/avatar.png",
    ],
)
def test_download_blocks_unsafe_avatar_urls(
    respx_mock: httpx2_respx.Router, unsafe_url: str
) -> None:
    """Loopback, private, link-local, and non-HTTP URLs are rejected before any request."""
    # A route that would answer, so the test fails if the URL gets through, not just on a refusal.
    anything = respx_mock.route().respond(200, content=b"bytes")
    assert avatars.download_avatar_bytes_sync(unsafe_url) is None
    assert not anything.called


def test_download_follows_a_redirect_to_a_public_host(respx_mock: httpx2_respx.Router) -> None:
    """A redirect to a CDN is followed, so avatars served that way still download."""
    respx_mock.get(_URL).respond(302, headers={"location": _CDN_URL})
    respx_mock.get(_CDN_URL).respond(200, content=b"cdn-bytes")
    assert avatars.download_avatar_bytes_sync(_URL) == b"cdn-bytes"


def test_download_refuses_a_redirect_to_an_internal_host(respx_mock: httpx2_respx.Router) -> None:
    """Each redirect target is checked, so a redirect cannot reach an internal address."""
    respx_mock.get(_URL).respond(302, headers={"location": _INTERNAL_URL})
    internal = respx_mock.get(_INTERNAL_URL).respond(200, content=b"secret")
    assert avatars.download_avatar_bytes_sync(_URL) is None
    assert not internal.called


def test_download_gives_up_after_too_many_redirects(respx_mock: httpx2_respx.Router) -> None:
    """A redirect loop ends with None instead of running forever."""
    respx_mock.get(_URL).respond(302, headers={"location": _URL})
    assert avatars.download_avatar_bytes_sync(_URL) is None


async def _download_async(url: str) -> bytes | None:
    async with httpx2.AsyncClient() as client:
        return await avatars._download_avatar_bytes_async(client, url)


def test_async_download_follows_a_redirect(respx_mock: httpx2_respx.Router) -> None:
    """The async path follows redirects the same way."""
    respx_mock.get(_URL).respond(301, headers={"location": _CDN_URL})
    respx_mock.get(_CDN_URL).respond(200, content=b"cdn-bytes")
    assert asyncio.run(_download_async(_URL)) == b"cdn-bytes"


def test_async_download_blocks_an_internal_host(respx_mock: httpx2_respx.Router) -> None:
    """The async check resolves through the event loop and still refuses internal addresses."""
    internal = respx_mock.get(_INTERNAL_URL).respond(200, content=b"secret")
    assert asyncio.run(_download_async(_INTERNAL_URL)) is None
    assert not internal.called


def test_nat64_address_of_a_public_host_is_allowed() -> None:
    """On an IPv6-only network with DNS64, an IPv4-only CDN resolves into the NAT64 prefix."""
    assert avatars._all_global(
        [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("64:ff9b::5db8:d70e", 0))]
    )


def test_empty_lookup_result_is_refused() -> None:
    """A lookup that returns no address leaves nothing to check, so the URL is not trusted."""
    assert avatars._all_global([]) is False


@pytest.mark.parametrize("status", [302, 307])
def test_redirect_status_without_location_returns_none(
    respx_mock: httpx2_respx.Router, status: int
) -> None:
    """A redirect status with no Location header is a failed download, not a KeyError."""
    respx_mock.get(_URL).respond(status)
    assert avatars.download_avatar_bytes_sync(_URL) is None
    assert asyncio.run(_download_async(_URL)) is None
