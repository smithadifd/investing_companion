"""Trusted-proxy-aware client IP resolution (rate-limit identity, fix #3).

X-Forwarded-For is only honored when the direct peer is a configured trusted
proxy — otherwise a client could spoof its rate-limit key. DB-free.
"""

import logging

import pytest
from starlette.requests import Request

from app.core.config import Settings
from app.core.config import settings as app_settings
from app.core.dependencies import get_client_ip


def _req(peer, xff=None):
    headers = []
    if xff is not None:
        headers.append((b"x-forwarded-for", xff.encode()))
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "scheme": "http",
        "headers": headers,
        "client": (peer, 12345) if peer else None,
        "server": ("test", 80),
    }
    return Request(scope)


def test_untrusted_peer_xff_is_ignored(monkeypatch):
    """Spoofed XFF from a direct, untrusted client must NOT be honored."""
    monkeypatch.setattr(app_settings, "TRUSTED_PROXIES", [])
    req = _req("203.0.113.9", xff="1.2.3.4")  # attacker claims to be 1.2.3.4
    assert get_client_ip(req) == "203.0.113.9"  # real peer wins


def test_trusted_proxy_xff_is_honored(monkeypatch):
    monkeypatch.setattr(app_settings, "TRUSTED_PROXIES", ["10.0.0.1"])
    req = _req("10.0.0.1", xff="198.51.100.7")
    assert get_client_ip(req) == "198.51.100.7"


def test_trusted_proxy_returns_rightmost_untrusted_in_chain(monkeypatch):
    """With trusted proxies appended, the real client is the rightmost address
    that is not itself a trusted proxy."""
    monkeypatch.setattr(app_settings, "TRUSTED_PROXIES", ["10.0.0.0/8"])
    # client -> edge proxy (10.x) -> app proxy (10.x); XFF: client, edge
    req = _req("10.0.0.2", xff="198.51.100.7, 10.0.0.9")
    assert get_client_ip(req) == "198.51.100.7"


def test_cidr_trusted_proxy(monkeypatch):
    monkeypatch.setattr(app_settings, "TRUSTED_PROXIES", ["172.16.0.0/12"])
    req = _req("172.16.5.5", xff="8.8.8.8")
    assert get_client_ip(req) == "8.8.8.8"


def test_peer_not_in_trusted_list_ignores_xff(monkeypatch):
    monkeypatch.setattr(app_settings, "TRUSTED_PROXIES", ["10.0.0.1"])
    req = _req("192.0.2.50", xff="8.8.8.8")
    assert get_client_ip(req) == "192.0.2.50"


def test_no_client_no_xff_returns_none(monkeypatch):
    monkeypatch.setattr(app_settings, "TRUSTED_PROXIES", [])
    req = _req(None)
    assert get_client_ip(req) is None


def test_trusted_proxy_no_xff_falls_back_to_peer(monkeypatch):
    monkeypatch.setattr(app_settings, "TRUSTED_PROXIES", ["10.0.0.1"])
    req = _req("10.0.0.1")
    assert get_client_ip(req) == "10.0.0.1"


def test_malformed_trusted_proxy_entry_is_ignored(monkeypatch):
    monkeypatch.setattr(app_settings, "TRUSTED_PROXIES", ["not-an-ip", "10.0.0.1"])
    req = _req("10.0.0.1", xff="8.8.8.8")
    assert get_client_ip(req) == "8.8.8.8"  # malformed entry skipped, valid one honored


@pytest.mark.parametrize(
    "configured,positions",
    [
        pytest.param(["10.0.0.9", "not-an-ip"], [2], id="list"),
        pytest.param(["10.0.0.9", "", "not-an-ip"], [2, 3], id="list-with-empty-entry"),
        pytest.param("10.0.0.9, not-an-ip", [2], id="text"),
        pytest.param("10.0.0.9,,not-an-ip", [2], id="text-with-empty-part"),
    ],
)
def test_malformed_entry_line_names_the_position_not_the_value(
    monkeypatch, caplog, configured, positions
):
    """The number counts the parsed list, where a text value has lost its empty parts."""
    entries = Settings.parse_trusted_proxies(configured)
    monkeypatch.setattr(app_settings, "TRUSTED_PROXIES", entries)
    with caplog.at_level(logging.DEBUG, logger="app.core.dependencies"):
        assert get_client_ip(_req("192.0.2.50")) == "192.0.2.50"
    lines = [
        (r.levelno, r.getMessage())
        for r in caplog.records
        if r.name == "app.core.dependencies"
    ]
    assert lines == [
        (
            logging.WARNING,
            f"Ignoring malformed TRUSTED_PROXIES entry {n}: not an address or network "
            "(empty parts of a comma-separated value are not counted)",
        )
        for n in positions
    ]
    assert all("not-an-ip" not in message for _, message in lines)
