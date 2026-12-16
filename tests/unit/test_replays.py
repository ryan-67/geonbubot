"""Replay fetch against a fake HTTP transport. No network."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

import pytest

from geonbubot.data.http import HttpResponse, PoliteClient
from geonbubot.data.replays import (
    FetchReplaysResult,
    ReplayFetchError,
    fetch_replays,
    hash_username,
    parse_search_page,
    replay_url,
    search_url,
)

_PLAYERS = ("player-one", "player-two")


class _Clock:
    def monotonic(self) -> float:
        return 0.0

    def sleep(self, seconds: float) -> None:
        return None


class _Script:
    def __init__(self, routes: dict[str, list[HttpResponse]]) -> None:
        self._routes = {url: list(items) for url, items in routes.items()}
        self.calls: list[str] = []

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        self.calls.append(url)
        items = self._routes[url]
        if len(items) > 1:
            return items.pop(0)
        return items[0]


def _client(routes: dict[str, list[HttpResponse]]) -> tuple[PoliteClient, _Script]:
    script = _Script(routes)
    return PoliteClient(transport=script, clock=_Clock(), min_interval=0), script


def _search_row(
    replay_id: str,
    uploadtime: int,
    rating: int | None,
    *,
    private: int = 0,
    password: str | None = "x",
    players: tuple[str, ...] = _PLAYERS,
) -> dict[str, object]:
    return {
        "id": replay_id,
        "format": "[Gen 6] Random Battle",
        "players": list(players),
        "rating": rating,
        "private": private,
        "password": password,
        "uploadtime": uploadtime,
    }


def _replay(
    replay_id: str,
    uploadtime: int,
    rating: int | None,
    *,
    players: tuple[str, ...] = _PLAYERS,
) -> dict[str, object]:
    return {
        "id": replay_id,
        "format": "[Gen 6] Random Battle",
        "formatid": "gen6randombattle",
        "players": list(players),
        "log": "|start",
        "inputlog": ">version abc\n>start",
        "uploadtime": uploadtime,
        "views": "0",
        "rating": rating,
        "private": 0,
        "password": "x",
    }


def _body(payload: object) -> HttpResponse:
    return HttpResponse(
        status=200,
        headers={},
        body=json.dumps(payload).encode("utf-8"),
    )


def test_side_server_replay_ids_are_accepted() -> None:
    page = parse_search_page(
        [
            {
                "id": "rom-gen6randombattle-3010069",
                "uploadtime": 100,
                "rating": None,
                "private": 0,
                "password": None,
                "players": ["player-one", "player-two"],
            }
        ]
    )
    assert page.hits[0].replay_id == "rom-gen6randombattle-3010069"
    with pytest.raises(ReplayFetchError, match="Replay id"):
        parse_search_page(
            [{"id": "../gen6randombattle-1", "uploadtime": 1, "rating": None}],
        )


def test_hash_username_is_stable_and_not_the_name() -> None:
    hashed = hash_username("Player-One")
    assert hashed == hash_username("player-one")
    assert hashed != hash_username("player-two")
    assert len(hashed) == 16
    assert hashed != "player-one"
    int(hashed, 16)


def test_fetch_pages_downloads_and_strips_secrets(tmp_path: Path) -> None:
    first = search_url()
    second = search_url(before=90)
    third = search_url(before=80)
    routes = {
        first: [
            _body(
                [
                    _search_row("gen6randombattle-1", 100, 1600),
                    _search_row("gen6randombattle-2", 90, None),
                ]
            )
        ],
        second: [_body([_search_row("gen6randombattle-3", 80, 1400)])],
        third: [_body([])],
        replay_url("gen6randombattle-1"): [_body(_replay("gen6randombattle-1", 100, 1600))],
        replay_url("gen6randombattle-2"): [_body(_replay("gen6randombattle-2", 90, None))],
        replay_url("gen6randombattle-3"): [_body(_replay("gen6randombattle-3", 80, 1400))],
    }
    client, script = _client(routes)
    result = fetch_replays(tmp_path, limit=10, max_requests=20, client=client)
    assert result == FetchReplaysResult(
        downloaded=3,
        skipped_cached=0,
        skipped_rating=0,
        skipped_private=0,
        requests=6,
        exhausted=True,
        cache_dir=tmp_path,
    )
    assert script.calls == [
        first,
        replay_url("gen6randombattle-1"),
        replay_url("gen6randombattle-2"),
        second,
        replay_url("gen6randombattle-3"),
        third,
    ]
    raw = json.loads((tmp_path / "raw" / "gen6randombattle-1.json").read_text(encoding="utf-8"))
    assert "password" not in raw
    assert raw["players"] == ["player-one", "player-two"]
    index = (tmp_path / "index.jsonl").read_text(encoding="utf-8")
    assert "player-one" not in index
    assert "player-two" not in index
    assert hash_username("player-one") in index
    assert '"password"' not in index
    stored = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert stored["exhausted"] is True
    assert stored["pending"] == []
    assert "player-one" not in json.dumps(stored)


def test_min_rating_skips_unrated_and_low_rows(tmp_path: Path) -> None:
    first = search_url()
    second = search_url(before=90)
    third = search_url(before=80)
    routes = {
        first: [
            _body(
                [
                    _search_row("gen6randombattle-1", 100, 1600),
                    _search_row("gen6randombattle-2", 90, None),
                ]
            )
        ],
        second: [_body([_search_row("gen6randombattle-4", 80, 1400, private=1)])],
        third: [_body([])],
        replay_url("gen6randombattle-1"): [_body(_replay("gen6randombattle-1", 100, 1600))],
    }
    client, script = _client(routes)
    result = fetch_replays(
        tmp_path,
        limit=10,
        min_rating=1500,
        max_requests=20,
        client=client,
    )
    assert result.downloaded == 1
    assert result.skipped_rating == 1
    assert result.skipped_private == 1
    assert replay_url("gen6randombattle-4") not in script.calls
    assert (tmp_path / "raw" / "gen6randombattle-2.json").exists() is False


def test_resume_continues_pending_without_repeating_downloads(tmp_path: Path) -> None:
    first = search_url()
    second = search_url(before=90)
    routes = {
        first: [
            _body(
                [
                    _search_row("gen6randombattle-1", 100, 1600),
                    _search_row("gen6randombattle-2", 90, 1510),
                ]
            )
        ],
        second: [_body([])],
        replay_url("gen6randombattle-1"): [_body(_replay("gen6randombattle-1", 100, 1600))],
        replay_url("gen6randombattle-2"): [_body(_replay("gen6randombattle-2", 90, 1510))],
    }
    client, script = _client(routes)
    first_result = fetch_replays(tmp_path, limit=1, max_requests=10, client=client)
    assert first_result.downloaded == 1
    second_result = fetch_replays(tmp_path, limit=1, max_requests=10, client=client)
    assert second_result.downloaded == 1
    assert script.calls.count(replay_url("gen6randombattle-1")) == 1
    assert script.calls.count(replay_url("gen6randombattle-2")) == 1
    with pytest.raises(ReplayFetchError, match="min_rating"):
        fetch_replays(tmp_path, limit=1, min_rating=1500, max_requests=10, client=client)


def test_429_on_a_replay_is_retried(tmp_path: Path) -> None:
    first = search_url()
    nxt = search_url(before=100)
    replay = replay_url("gen6randombattle-1")
    routes = {
        first: [_body([_search_row("gen6randombattle-1", 100, 1200)])],
        nxt: [_body([])],
        replay: [
            HttpResponse(status=429, headers={"retry-after": "0"}, body=b""),
            _body(_replay("gen6randombattle-1", 100, 1200)),
        ],
    }
    client, script = _client(routes)
    result = fetch_replays(tmp_path, limit=1, max_requests=10, client=client)
    assert result.downloaded == 1
    assert script.calls.count(replay) == 2
    assert client.retries == 1
