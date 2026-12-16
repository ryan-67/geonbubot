"""Public gen6randombattle replay fetcher.

Search pages come from ``replay.pokemonshowdown.com/search.json``. Full
replays are ``/<id>.json``. The ``rating`` query parameter is ignored by the
server (checked 2026-12-16), so ``min_rating`` is applied here. ``rating`` on
a hit is an int or null.

Search rows include a ``password`` field. It is never written to disk, logged,
or returned. Raw replay JSON, with that field removed, stays in the gitignored
cache. The derived index stores sha256 prefixes of usernames instead of names.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from geonbubot.data.http import HttpError, PoliteClient
from geonbubot.formats import BATTLE_FORMAT

SEARCH_ENDPOINT = "https://replay.pokemonshowdown.com/search.json"
REPLAY_ORIGIN = "https://replay.pokemonshowdown.com"
# Main-server ids are ``gen6randombattle-<digits>``. A side server prefixes its
# own id, for example ``rom-gen6randombattle-3010069``. Dots and slashes are
# rejected so the id is safe as a cache filename.
_REPLAY_ID = re.compile(rf"^[a-z0-9-]*{BATTLE_FORMAT}-[0-9]+$")
_USER_HASH_PREFIX = "geonbubot-user:v1:"
_MAX_REQUESTS = 8000


class ReplayFetchError(RuntimeError):
    """The replay API returned an unexpected shape, or the cache cursor conflicts."""


@dataclass(frozen=True)
class SearchHit:
    """One public search row, without players or passwords."""

    replay_id: str
    uploadtime: int
    rating: int | None
    private: int


@dataclass(frozen=True)
class SearchPage:
    """A search page and how many rows carried a non-null password."""

    hits: tuple[SearchHit, ...]
    nonnull_passwords: int


@dataclass(frozen=True)
class ReplayRecord:
    """Derived replay metadata. Usernames are hashes, never the raw names."""

    replay_id: str
    uploadtime: int
    rating: int | None
    player_hashes: tuple[str, ...]


@dataclass(frozen=True)
class FetchReplaysResult:
    """What one ``fetch_replays`` call did. Counts only; no usernames."""

    downloaded: int
    skipped_cached: int
    skipped_rating: int
    skipped_private: int
    requests: int
    exhausted: bool
    cache_dir: Path


@dataclass
class _Cursor:
    before: int | None
    pending: list[str]
    exhausted: bool
    min_rating: int | None


def hash_username(name: str) -> str:
    """Stable 16-hex-digit id for a Showdown username.

    The input is casefolded. This is a join key for derived tables, not a
    secret. The same name always hashes to the same prefix.
    """
    if not isinstance(name, str) or not name:
        raise ValueError("Username must be a non-empty string.")
    digest = hashlib.sha256(f"{_USER_HASH_PREFIX}{name.casefold()}".encode()).hexdigest()
    return digest[:16]


def search_url(*, before: int | None = None, rating: int | None = None) -> str:
    """Build a search URL. ``rating`` is only used to probe whether the server honors it."""
    params: dict[str, str] = {"format": BATTLE_FORMAT}
    if before is not None:
        params["before"] = str(before)
    if rating is not None:
        params["rating"] = str(rating)
    return f"{SEARCH_ENDPOINT}?{urllib.parse.urlencode(params)}"


def replay_url(replay_id: str) -> str:
    """URL of one full public replay."""
    _require_replay_id(replay_id)
    return f"{REPLAY_ORIGIN}/{replay_id}.json"


def parse_search_page(payload: object) -> SearchPage:
    """Parse a search.json body. Passwords are counted and dropped."""
    if not isinstance(payload, list):
        raise ReplayFetchError("search.json must return a list.")
    hits: list[SearchHit] = []
    passwords = 0
    for index, row in enumerate(payload):
        hit, leaked = _parse_search_row(row, index=index)
        hits.append(hit)
        passwords += leaked
    return SearchPage(hits=tuple(hits), nonnull_passwords=passwords)


def fetch_replays(
    cache_dir: Path,
    *,
    limit: int,
    min_rating: int | None = None,
    max_requests: int = 100,
    min_interval: float = 1.0,
    client: PoliteClient | None = None,
) -> FetchReplaysResult:
    """Download up to ``limit`` full replays into ``cache_dir``.

    Already cached ids are skipped. The cursor in ``state.json`` resumes the
    next run. A different ``min_rating`` than the one stored in the cursor is
    refused, because pages already passed would not be scanned again.
    """
    if limit < 1:
        raise ValueError("limit must be at least 1.")
    if min_rating is not None and min_rating < 0:
        raise ValueError("min_rating must be >= 0.")
    _check_request_budget(max_requests)
    http = client if client is not None else PoliteClient(min_interval=min_interval)
    raw_dir = cache_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    cursor = _load_cursor(cache_dir / "state.json", min_rating)
    cached = {path.stem for path in raw_dir.glob("*.json")}
    seen = set(cursor.pending)
    downloaded = 0
    skipped_cached = 0
    skipped_rating = 0
    skipped_private = 0
    requests = 0

    while downloaded < limit:
        if not cursor.pending:
            if cursor.exhausted or requests >= max_requests:
                break
            try:
                payload = http.get_json(search_url(before=cursor.before))
            except HttpError as exc:
                raise ReplayFetchError(str(exc)) from exc
            page = parse_search_page(payload)
            requests += 1
            accepted, cache_skips, rating_skips, private_skips = _select_hits(
                page.hits,
                seen,
                cached,
                min_rating,
            )
            skipped_cached += cache_skips
            skipped_rating += rating_skips
            skipped_private += private_skips
            cursor.pending.extend(accepted)
            cursor.before, moved = _advance_before(page.hits, cursor.before)
            if not page.hits or not moved:
                cursor.exhausted = True
            _save_cursor(cache_dir / "state.json", cursor)
            continue
        if requests >= max_requests:
            break
        replay_id = cursor.pending[0]
        if replay_id in cached:
            cursor.pending.pop(0)
            skipped_cached += 1
            _save_cursor(cache_dir / "state.json", cursor)
            continue
        record = _download_replay(http, raw_dir, replay_id)
        requests += 1
        _append_index(cache_dir / "index.jsonl", record)
        cached.add(replay_id)
        cursor.pending.pop(0)
        downloaded += 1
        _save_cursor(cache_dir / "state.json", cursor)

    return FetchReplaysResult(
        downloaded=downloaded,
        skipped_cached=skipped_cached,
        skipped_rating=skipped_rating,
        skipped_private=skipped_private,
        requests=requests,
        exhausted=cursor.exhausted and not cursor.pending,
        cache_dir=cache_dir,
    )


def _select_hits(
    hits: tuple[SearchHit, ...],
    seen: set[str],
    cached: set[str],
    min_rating: int | None,
) -> tuple[list[str], int, int, int]:
    accepted: list[str] = []
    skipped_cached = 0
    skipped_rating = 0
    skipped_private = 0
    for hit in hits:
        if hit.replay_id in seen:
            continue
        seen.add(hit.replay_id)
        if hit.replay_id in cached:
            skipped_cached += 1
            continue
        if hit.private != 0:
            skipped_private += 1
            continue
        if not _rating_ok(hit.rating, min_rating):
            skipped_rating += 1
            continue
        accepted.append(hit.replay_id)
    return accepted, skipped_cached, skipped_rating, skipped_private


def _rating_ok(rating: int | None, min_rating: int | None) -> bool:
    if min_rating is None:
        return True
    return rating is not None and rating >= min_rating


def _advance_before(hits: tuple[SearchHit, ...], current: int | None) -> tuple[int | None, bool]:
    """Return the next exclusive cursor and whether it moved strictly backward."""
    if not hits:
        return current, False
    oldest = min(hit.uploadtime for hit in hits)
    if current is not None and oldest >= current:
        return current, False
    return oldest, True


def _download_replay(client: PoliteClient, raw_dir: Path, replay_id: str) -> ReplayRecord:
    url = replay_url(replay_id)
    try:
        payload = client.get_json(url)
    except HttpError as exc:
        raise ReplayFetchError(str(exc)) from exc
    cleaned, record = _derived_replay(payload, expected_id=replay_id)
    _atomic_text(raw_dir / f"{replay_id}.json", json.dumps(cleaned, ensure_ascii=False) + "\n")
    return record


def _derived_replay(payload: object, *, expected_id: str) -> tuple[dict[str, object], ReplayRecord]:
    if not isinstance(payload, dict):
        raise ReplayFetchError("Replay JSON must be an object.")
    replay_id = payload.get("id")
    if replay_id != expected_id:
        raise ReplayFetchError("Replay id did not match the requested id.")
    uploadtime = payload.get("uploadtime")
    if isinstance(uploadtime, bool) or not isinstance(uploadtime, int):
        raise ReplayFetchError("Replay JSON is missing uploadtime.")
    if "rating" not in payload:
        raise ReplayFetchError("Replay JSON is missing rating.")
    rating = _optional_rating(payload.get("rating"), where="replay")
    players = payload.get("players")
    if (
        not isinstance(players, list)
        or not players
        or not all(isinstance(name, str) and name for name in players)
    ):
        raise ReplayFetchError("Replay JSON is missing players.")
    cleaned: dict[str, object] = {}
    for key, value in payload.items():
        if key == "password":
            continue
        if not isinstance(key, str):
            raise ReplayFetchError("Replay JSON has a non-string key.")
        cleaned[key] = value
    hashes = tuple(hash_username(name) for name in players)
    record = ReplayRecord(
        replay_id=expected_id,
        uploadtime=uploadtime,
        rating=rating,
        player_hashes=hashes,
    )
    return cleaned, record


def _parse_search_row(row: object, *, index: int) -> tuple[SearchHit, int]:
    if not isinstance(row, dict):
        raise ReplayFetchError(f"Search row {index} is not an object.")
    replay_id = row.get("id")
    if not isinstance(replay_id, str):
        raise ReplayFetchError(f"Search row {index} is missing an id.")
    _require_replay_id(replay_id)
    uploadtime = row.get("uploadtime")
    if isinstance(uploadtime, bool) or not isinstance(uploadtime, int):
        raise ReplayFetchError(f"Search row {index} is missing uploadtime.")
    if "rating" not in row:
        raise ReplayFetchError(f"Search row {index} is missing rating.")
    rating = _optional_rating(row.get("rating"), where=f"search row {index}")
    private_raw = row.get("private", 0)
    if isinstance(private_raw, bool) or not isinstance(private_raw, int):
        raise ReplayFetchError(f"Search row {index} has a bad private flag.")
    leaked = 1 if row.get("password") is not None else 0
    hit = SearchHit(
        replay_id=replay_id,
        uploadtime=uploadtime,
        rating=rating,
        private=private_raw,
    )
    return hit, leaked


def _optional_rating(value: object, *, where: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ReplayFetchError(f"{where} rating has an unexpected type.")
    return value


def _require_replay_id(replay_id: str) -> None:
    if _REPLAY_ID.fullmatch(replay_id) is None:
        raise ReplayFetchError("Replay id is not a gen6randombattle id.")


def _check_request_budget(max_requests: int) -> None:
    if max_requests < 1 or max_requests > _MAX_REQUESTS:
        raise ValueError(f"max_requests must be from 1 to {_MAX_REQUESTS}.")


def _load_cursor(path: Path, min_rating: int | None) -> _Cursor:
    if not path.is_file():
        return _Cursor(before=None, pending=[], exhausted=False, min_rating=min_rating)
    try:
        payload: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReplayFetchError("Could not read the replay cursor.") from exc
    if not isinstance(payload, dict):
        raise ReplayFetchError("Replay cursor is not an object.")
    if payload.get("format") != BATTLE_FORMAT:
        raise ReplayFetchError("Replay cursor is for a different format.")
    stored = payload.get("min_rating")
    if stored is not None and (isinstance(stored, bool) or not isinstance(stored, int)):
        raise ReplayFetchError("Replay cursor has a bad min_rating.")
    if stored != min_rating:
        raise ReplayFetchError(
            "This cache cursor was built with a different min_rating. "
            "Use a new --cache directory to change the filter."
        )
    before = payload.get("before")
    if before is not None and (isinstance(before, bool) or not isinstance(before, int)):
        raise ReplayFetchError("Replay cursor has a bad before timestamp.")
    pending_raw = payload.get("pending")
    if not isinstance(pending_raw, list) or not all(isinstance(item, str) for item in pending_raw):
        raise ReplayFetchError("Replay cursor has a bad pending list.")
    for replay_id in pending_raw:
        _require_replay_id(replay_id)
    exhausted = payload.get("exhausted")
    if not isinstance(exhausted, bool):
        raise ReplayFetchError("Replay cursor has a bad exhausted flag.")
    return _Cursor(
        before=before,
        pending=list(pending_raw),
        exhausted=exhausted,
        min_rating=min_rating,
    )


def _save_cursor(path: Path, cursor: _Cursor) -> None:
    payload = {
        "format": BATTLE_FORMAT,
        "before": cursor.before,
        "pending": cursor.pending,
        "exhausted": cursor.exhausted,
        "min_rating": cursor.min_rating,
    }
    _atomic_text(path, json.dumps(payload, indent=2) + "\n")


def _append_index(path: Path, record: ReplayRecord) -> None:
    line = {
        "id": record.replay_id,
        "uploadtime": record.uploadtime,
        "rating": record.rating,
        "player_hashes": list(record.player_hashes),
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, separators=(",", ":")) + "\n")


def _atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)
