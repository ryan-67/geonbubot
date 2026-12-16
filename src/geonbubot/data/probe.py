"""Count recent public gen6randombattle replays by rating.

Uses search pages only. Full replays are not downloaded, and usernames are
not read into the report.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import UTC, datetime

from geonbubot.data.http import PoliteClient
from geonbubot.data.replays import SearchHit, parse_search_page, search_url
from geonbubot.formats import BATTLE_FORMAT

_BUCKETS = (
    "unrated",
    "below 1000",
    "1000-1099",
    "1100-1199",
    "1200-1299",
    "1300-1399",
    "1400-1499",
    "1500-1599",
    "1600-1699",
    "1700-1799",
    "1800 and above",
)


@dataclass(frozen=True)
class ReplayProbe:
    """Counts from one capped search. No usernames."""

    fetched_on: str
    max_requests: int
    requests: int
    retries: int
    replays: int
    newest_uploadtime: int | None
    oldest_uploadtime: int | None
    exhausted: bool
    ambiguous_boundaries: int
    nonnull_passwords: int
    id_prefixes: tuple[tuple[str, int], ...]
    control_hits: int | None
    control_below_1600: int | None
    buckets: tuple[tuple[str, int], ...]
    at_least_1500: int
    at_least_1550: int
    at_least_1640: int


def bucket_for(rating: int | None) -> str:
    """Rating bucket label. ``None`` is ``unrated``."""
    if rating is None:
        return "unrated"
    if rating < 1000:
        return "below 1000"
    if rating >= 1800:
        return "1800 and above"
    lower = (rating // 100) * 100
    return f"{lower}-{lower + 99}"


def probe_replays(
    *,
    client: PoliteClient | None = None,
    max_requests: int = 200,
    fetched_on: str | None = None,
) -> ReplayProbe:
    """Page the public search until it is empty or ``max_requests`` is spent.

    One control request adds ``rating=1600``. If that page still contains
    lower ratings, the server ignored the parameter. The control page is not
    added to the counts.
    """
    if max_requests < 1 or max_requests > 300:
        raise ValueError("max_requests must be from 1 to 300.")
    http = client if client is not None else PoliteClient()
    stamp = fetched_on if fetched_on is not None else datetime.now(UTC).date().isoformat()
    retries_before = http.retries
    counts = dict.fromkeys(_BUCKETS, 0)
    seen: set[str] = set()
    rated: list[int] = []
    newest: int | None = None
    oldest: int | None = None
    ambiguous = 0
    passwords = 0
    prefixes: dict[str, int] = {}
    before: int | None = None
    exhausted = False
    requests = 0
    control_hits: int | None = None
    control_below: int | None = None
    ran_control = False

    while requests < max_requests and not exhausted:
        page = parse_search_page(http.get_json(search_url(before=before)))
        requests += 1
        passwords += page.nonnull_passwords
        if not page.hits:
            exhausted = True
        else:
            if _ambiguous_boundary(page.hits):
                ambiguous += 1
            fresh = [hit for hit in page.hits if hit.replay_id not in seen]
            if not fresh:
                exhausted = True
            else:
                for hit in fresh:
                    seen.add(hit.replay_id)
                    label = _id_prefix(hit.replay_id)
                    prefixes[label] = prefixes.get(label, 0) + 1
                    counts[bucket_for(hit.rating)] += 1
                    if hit.rating is not None:
                        rated.append(hit.rating)
                    newest = hit.uploadtime if newest is None else max(newest, hit.uploadtime)
                    oldest = hit.uploadtime if oldest is None else min(oldest, hit.uploadtime)
                nxt, moved = _next_before(page.hits, before)
                if not moved:
                    exhausted = True
                else:
                    before = nxt
        if requests % 25 == 0:
            print(
                f"probed {requests} requests, {len(seen)} replays",
                file=sys.stderr,
            )
        if not ran_control and requests < max_requests:
            control = parse_search_page(http.get_json(search_url(rating=1600)))
            requests += 1
            ran_control = True
            control_hits = len(control.hits)
            control_below = sum(
                1 for hit in control.hits if hit.rating is not None and hit.rating < 1600
            )

    return ReplayProbe(
        fetched_on=stamp,
        max_requests=max_requests,
        requests=requests,
        retries=http.retries - retries_before,
        replays=len(seen),
        newest_uploadtime=newest,
        oldest_uploadtime=oldest,
        exhausted=exhausted,
        ambiguous_boundaries=ambiguous,
        nonnull_passwords=passwords,
        id_prefixes=tuple(sorted(prefixes.items(), key=lambda item: (-item[1], item[0]))),
        control_hits=control_hits,
        control_below_1600=control_below,
        buckets=tuple((name, counts[name]) for name in _BUCKETS),
        at_least_1500=sum(rating >= 1500 for rating in rated),
        at_least_1550=sum(rating >= 1550 for rating in rated),
        at_least_1640=sum(rating >= 1640 for rating in rated),
    )


def render_probe_markdown(report: ReplayProbe) -> str:
    """Markdown report. It has counts, the method, and no usernames."""
    if report.exhausted:
        coverage = (
            "The search returned an empty page, or a page that did not move "
            "backward, so this is every public replay that pagination returned."
        )
    else:
        coverage = (
            "The request cap was hit while pages were still non-empty, so this "
            "is a recent prefix of the public log, not the whole archive."
        )
    if report.control_hits is None or report.control_below_1600 is None:
        rating_note = (
            "No control request was sent. `--min-rating` on the fetcher is "
            "applied locally and does not rely on a server-side rating filter."
        )
    elif report.control_below_1600 > 0:
        rating_note = (
            f"A control request with `rating=1600` still returned "
            f"{report.control_below_1600} hits rated below 1600 "
            f"(page size {report.control_hits}). The server did not apply that "
            "parameter. `--min-rating` is filtered locally, and unrated replays "
            "are skipped when it is set."
        )
    else:
        rating_note = (
            f"A control request with `rating=1600` returned {report.control_hits} "
            "hits, none rated below 1600. This run does not prove whether the "
            "server honors `rating`. `--min-rating` is filtered locally."
        )
    span = _span(report)
    lines = [
        "# gen6randombattle replay probe",
        "",
        f"Counted on {report.fetched_on} (UTC) from the public replay search API.",
        "",
        "## Method",
        "",
        "- Endpoint: `https://replay.pokemonshowdown.com/search.json?format=gen6randombattle`.",
        "- Pagination: `before` is the oldest `uploadtime` on the page. The next",
        "  page is requested until the response is empty, the cursor does not",
        "  move backward, or the request cap is hit.",
        "- Each search hit includes `rating` (integer or null) and `uploadtime`.",
        "  Null is an unrated game. Hits are deduplicated by replay id.",
        f"- {rating_note}",
        "- Requests are throttled to at most 1 per second, with a descriptive",
        "  User-Agent and retries on HTTP 429 and 5xx.",
        f"- This run made {report.requests} HTTP requests against a cap of "
        f"{report.max_requests}. Extra retry attempts: {report.retries}.",
        f"- Replays counted: {report.replays}.",
        f"- Pages whose oldest timestamp was shared by more than one hit: "
        f"{report.ambiguous_boundaries}. A shared timestamp can skip a replay",
        "  with that same timestamp that did not fit on the page.",
        f"- Search rows include a `password` field. Values are not stored. "
        f"Non-null passwords on counted pages: {report.nonnull_passwords}.",
        f"- Replay id prefixes: {_prefix_sentence(report.id_prefixes)}",
        "- Usernames are not recorded in this document.",
        "- Full replays (`/<id>.json`) were not downloaded for this count.",
        f"- {coverage}",
        "",
        "## Span",
        "",
        span,
        "",
        "## Counts by rating",
        "",
        "| Bucket | Replays |",
        "| --- | ---: |",
    ]
    for name, count in report.buckets:
        lines.append(f"| {name} | {count} |")
    lines.extend(
        [
            f"| **total** | **{report.replays}** |",
            "",
            "Unrated replays are excluded from the threshold rows.",
            "",
            "## Thresholds",
            "",
            "These cut points are the ones in the design doc (behavior-cloning",
            "floor, competitive ladder, strong ladder). They are counts inside",
            "this probe, not a claim that a bot has reached them.",
            "",
            "| Threshold | Replays at or above |",
            "| --- | ---: |",
            f"| 1500 | {report.at_least_1500} |",
            f"| 1550 | {report.at_least_1550} |",
            f"| 1640 | {report.at_least_1640} |",
            "",
        ]
    )
    return "\n".join(lines)


def _id_prefix(replay_id: str) -> str:
    marker = f"{BATTLE_FORMAT}-"
    prefix = replay_id.split(marker, 1)[0]
    return prefix if prefix else "main"


def _prefix_sentence(prefixes: tuple[tuple[str, int], ...]) -> str:
    if not prefixes:
        return "none."
    parts = [f"`{name}` {count}" for name, count in prefixes]
    return ", ".join(parts) + "."


def _ambiguous_boundary(hits: tuple[SearchHit, ...]) -> bool:
    oldest = min(hit.uploadtime for hit in hits)
    return sum(1 for hit in hits if hit.uploadtime == oldest) > 1


def _next_before(hits: tuple[SearchHit, ...], current: int | None) -> tuple[int | None, bool]:
    oldest = min(hit.uploadtime for hit in hits)
    if current is not None and oldest >= current:
        return current, False
    return oldest, True


def _span(report: ReplayProbe) -> str:
    if report.newest_uploadtime is None or report.oldest_uploadtime is None:
        return "No replays were returned."
    newest = _utc(report.newest_uploadtime)
    oldest = _utc(report.oldest_uploadtime)
    return f"Newest upload {newest}. Oldest upload {oldest}."


def _utc(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp, tz=UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
