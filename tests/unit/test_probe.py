"""Replay rating probe against a fake search API."""

from __future__ import annotations

import json
from collections.abc import Mapping

from geonbubot.data.http import HttpResponse, PoliteClient
from geonbubot.data.probe import bucket_for, probe_replays, render_probe_markdown
from geonbubot.data.replays import search_url


class _Clock:
    def monotonic(self) -> float:
        return 0.0

    def sleep(self, seconds: float) -> None:
        return None


class _Script:
    def __init__(self, routes: dict[str, list[bytes]]) -> None:
        self._routes = routes
        self.calls: list[str] = []

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        self.calls.append(url)
        return HttpResponse(status=200, headers={}, body=self._routes[url])


def _row(replay_id: str, uploadtime: int, rating: int | None) -> dict[str, object]:
    return {
        "id": replay_id,
        "uploadtime": uploadtime,
        "rating": rating,
        "players": ["player-one", "player-two"],
        "password": None,
        "private": 0,
        "format": "[Gen 6] Random Battle",
    }


def test_bucket_edges() -> None:
    assert bucket_for(None) == "unrated"
    assert bucket_for(999) == "below 1000"
    assert bucket_for(1000) == "1000-1099"
    assert bucket_for(1599) == "1500-1599"
    assert bucket_for(1800) == "1800 and above"


def test_probe_counts_ratings_and_hides_names() -> None:
    first = search_url()
    control = search_url(rating=1600)
    second = search_url(before=90)
    routes = {
        first: json.dumps(
            [
                _row("gen6randombattle-1", 100, 1648),
                _row("gen6randombattle-2", 90, None),
            ]
        ).encode(),
        control: json.dumps(
            [
                _row("gen6randombattle-1", 100, 1000),
                _row("gen6randombattle-9", 80, 1599),
            ]
        ).encode(),
        second: b"[]",
    }
    script = _Script(routes)
    client = PoliteClient(transport=script, clock=_Clock(), min_interval=0)
    report = probe_replays(client=client, max_requests=10, fetched_on="2026-12-16")
    assert report.replays == 2
    assert report.exhausted is True
    assert report.requests == 3
    assert report.control_below_1600 == 2
    assert report.at_least_1500 == 1
    assert report.at_least_1640 == 1
    assert report.at_least_1550 == 1
    buckets = dict(report.buckets)
    assert buckets["unrated"] == 1
    assert buckets["1600-1699"] == 1
    assert report.id_prefixes == (("main", 2),)
    text = render_probe_markdown(report)
    assert "player-one" not in text
    assert "player-two" not in text
    assert "2026-12-16" in text
    assert "did not apply" in text
    assert script.calls == [first, control, second]


def test_ambiguous_timestamp_is_recorded() -> None:
    first = search_url()
    control = search_url(rating=1600)
    second = search_url(before=50)
    routes = {
        first: json.dumps(
            [
                _row("gen6randombattle-1", 50, 1100),
                _row("gen6randombattle-2", 50, 1100),
            ]
        ).encode(),
        control: b"[]",
        second: b"[]",
    }
    client = PoliteClient(transport=_Script(routes), clock=_Clock(), min_interval=0)
    report = probe_replays(client=client, max_requests=5, fetched_on="2026-12-16")
    assert report.ambiguous_boundaries == 1
    assert report.replays == 2
    assert "player-one" not in render_probe_markdown(report)
