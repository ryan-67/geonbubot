"""The data client throttles and retries without touching the network."""

from __future__ import annotations

from collections.abc import Mapping

import pytest

from geonbubot.data.http import HttpError, HttpResponse, PoliteClient, TransportError


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


class FakeTransport:
    def __init__(self, responses: list[HttpResponse | TransportError]) -> None:
        self._responses = list(responses)
        self.calls: list[str] = []
        self.user_agents: list[str] = []

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        self.calls.append(url)
        self.user_agents.append(headers["User-Agent"])
        item = self._responses.pop(0)
        if isinstance(item, TransportError):
            raise item
        return item


def _ok(body: bytes = b"{}") -> HttpResponse:
    return HttpResponse(status=200, headers={}, body=body)


def test_throttle_waits_between_attempts() -> None:
    clock = FakeClock()
    transport = FakeTransport([_ok(), _ok()])
    client = PoliteClient(transport=transport, clock=clock, min_interval=1.0, max_retries=0)
    client.get_bytes("https://example.test/a")
    client.get_bytes("https://example.test/b")
    assert clock.slept == [1.0]
    assert "geonbubot/" in transport.user_agents[0]
    assert "github.com/ryan-67/geonbubot" in transport.user_agents[0]


def test_retries_503_then_returns_body() -> None:
    clock = FakeClock()
    transport = FakeTransport(
        [
            HttpResponse(status=503, headers={}, body=b"nope"),
            _ok(b'{"ok":true}'),
        ]
    )
    client = PoliteClient(transport=transport, clock=clock, min_interval=0, max_retries=2)
    assert client.get_json("https://example.test/sets") == {"ok": True}
    assert client.retries == 1
    assert len(transport.calls) == 2


def test_retry_after_is_honored_on_429() -> None:
    clock = FakeClock()
    transport = FakeTransport(
        [
            HttpResponse(status=429, headers={"retry-after": "3"}, body=b""),
            _ok(b"[]"),
        ]
    )
    client = PoliteClient(transport=transport, clock=clock, min_interval=1.0, max_retries=1)
    assert client.get_bytes("https://example.test/search") == b"[]"
    assert clock.slept == [3.0]


def test_404_is_not_retried() -> None:
    transport = FakeTransport([HttpResponse(status=404, headers={}, body=b"missing")])
    client = PoliteClient(transport=transport, clock=FakeClock(), min_interval=0, max_retries=3)
    with pytest.raises(HttpError, match="HTTP 404"):
        client.get_bytes("https://example.test/missing")
    assert transport.calls == ["https://example.test/missing"]


def test_transport_errors_are_retried() -> None:
    clock = FakeClock()
    transport = FakeTransport([TransportError("down"), _ok(b"1")])
    client = PoliteClient(transport=transport, clock=clock, min_interval=0, max_retries=1)
    assert client.get_bytes("https://example.test/x") == b"1"
    assert client.retries == 1


def test_interval_below_half_second_is_rejected() -> None:
    with pytest.raises(ValueError, match=r"0\.5"):
        PoliteClient(min_interval=0.1)
