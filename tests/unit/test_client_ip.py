"""Client IP for the rate limits behind nginx and Azure's ingress (SEC-07, docs/deployment.md)."""

from __future__ import annotations

from starlette.requests import Request

from hotelflow.api.deps import client_ip
from hotelflow.api.settings import ApiSettings


def _request(headers: dict[str, str], peer: str = "10.0.0.9") -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "headers": raw, "client": (peer, 1234)})


TRUSTED = ApiSettings(jwt_secret="x" * 48, trusted_proxy=True)
DIRECT = ApiSettings(jwt_secret="x" * 48, trusted_proxy=False)


def test_sec07_nginx_client_header_wins_behind_two_proxies() -> None:
    req = _request(
        {"X-HotelFlow-Client-IP": "203.0.113.7", "X-Forwarded-For": "203.0.113.7, 10.0.0.4"}
    )
    assert client_ip(req, TRUSTED) == "203.0.113.7"


def test_sec07_without_the_header_the_rightmost_forwarded_entry_is_used() -> None:
    req = _request({"X-Forwarded-For": "1.1.1.1, 198.51.100.2"})
    assert client_ip(req, TRUSTED) == "198.51.100.2"


def test_sec07_headers_are_ignored_without_a_trusted_proxy() -> None:
    req = _request({"X-HotelFlow-Client-IP": "1.2.3.4", "X-Forwarded-For": "5.6.7.8"})
    assert client_ip(req, DIRECT) == "10.0.0.9"
