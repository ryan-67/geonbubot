"""Polite HTTP for the public set and replay endpoints.

Calls send a descriptive User-Agent, wait at least one second between attempts
by default (never more than two per second when the interval is lowered to
0.5s), and retry 429 and 5xx responses with exponential backoff.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Protocol

from geonbubot import __version__

USER_AGENT = (
    f"geonbubot/{__version__} (+https://github.com/ryan-67/geonbubot; public set and replay data)"
)

_RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})


class HttpError(RuntimeError):
    """A public data request failed, or the body was not JSON."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class TransportError(RuntimeError):
    """The connection failed before an HTTP status arrived."""


@dataclass(frozen=True)
class HttpResponse:
    """One HTTP response. The body is kept for the caller and is not logged."""

    status: int
    headers: Mapping[str, str]
    body: bytes


class Transport(Protocol):
    """GET a URL. Implementations raise :class:`TransportError` on disconnects."""

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        """Perform one GET."""


class Clock(Protocol):
    """Monotonic clock used to throttle and to back off."""

    def monotonic(self) -> float:
        """Seconds since an arbitrary start."""

    def sleep(self, seconds: float) -> None:
        """Wait for ``seconds``."""


class SystemClock:
    """The process clock."""

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)


class UrllibTransport:
    """stdlib transport. HTTP error statuses are returned, not raised."""

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        request = urllib.request.Request(url, headers=dict(headers), method="GET")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read()
                return HttpResponse(
                    status=response.status,
                    headers=_header_map(response.headers),
                    body=body,
                )
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            return HttpResponse(
                status=exc.code,
                headers=_header_map(exc.headers),
                body=raw,
            )
        except (urllib.error.URLError, TimeoutError) as exc:
            raise TransportError(f"Connection failed ({type(exc).__name__}).") from exc


def _header_map(headers: object) -> dict[str, str]:
    items = getattr(headers, "items", None)
    if not callable(items):
        return {}
    raw_items = items()
    if not isinstance(raw_items, Iterable):
        return {}
    mapped: dict[str, str] = {}
    for pair in raw_items:
        if not isinstance(pair, tuple) or len(pair) != 2:
            continue
        key, value = pair
        if isinstance(key, str) and isinstance(value, str):
            mapped[key.lower()] = value
    return mapped


class PoliteClient:
    """Throttled JSON client with retries.

    ``min_interval`` is the minimum gap between attempt start times. The
    default is 1 second. Tests pass ``0``. Values below 0.5 are rejected
    except for ``0``, so a caller cannot accidentally exceed two requests
    per second.
    """

    def __init__(
        self,
        *,
        transport: Transport | None = None,
        clock: Clock | None = None,
        min_interval: float = 1.0,
        max_retries: int = 5,
        timeout: float = 30.0,
        user_agent: str = USER_AGENT,
    ) -> None:
        if min_interval != 0 and min_interval < 0.5:
            raise ValueError("min_interval must be 0 (tests) or at least 0.5 seconds.")
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0.")
        self._transport = transport if transport is not None else UrllibTransport()
        self._clock = clock if clock is not None else SystemClock()
        self._min_interval = min_interval
        self._max_retries = max_retries
        self._timeout = timeout
        self._headers = {"User-Agent": user_agent, "Accept": "application/json"}
        self._next_attempt = 0.0
        self.retries = 0

    def get_bytes(self, url: str) -> bytes:
        """GET ``url`` and return the body. Raises :class:`HttpError` on failure."""
        last_transport: TransportError | None = None
        for attempt in range(self._max_retries + 1):
            self._acquire()
            try:
                response = self._transport.get(url, self._headers, self._timeout)
            except TransportError as exc:
                last_transport = exc
                if attempt >= self._max_retries:
                    break
                self.retries += 1
                self._clock.sleep(min(2.0**attempt, 30.0))
                continue
            if response.status == 200:
                return response.body
            if response.status in _RETRYABLE_STATUSES and attempt < self._max_retries:
                self.retries += 1
                self._clock.sleep(_retry_delay(attempt, response))
                continue
            raise HttpError(f"HTTP {response.status}.", status=response.status)
        raise HttpError("Request failed after retries.") from last_transport

    def get_json(self, url: str) -> object:
        """GET ``url`` and parse a JSON value. The raw body is not included in errors."""
        body = self.get_bytes(url)
        try:
            parsed: object = json.loads(body)
        except json.JSONDecodeError as exc:
            raise HttpError("Response was not valid JSON.") from exc
        return parsed

    def _acquire(self) -> None:
        now = self._clock.monotonic()
        if now < self._next_attempt:
            self._clock.sleep(self._next_attempt - now)
            now = self._clock.monotonic()
        self._next_attempt = now + self._min_interval


def _retry_delay(attempt: int, response: HttpResponse) -> float:
    header = response.headers.get("retry-after")
    if header is not None:
        try:
            seconds = float(header)
        except ValueError:
            seconds = -1.0
        if seconds >= 0:
            return min(seconds, 60.0)
    return min(2.0**attempt, 30.0)
