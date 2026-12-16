# gen6randombattle replay probe

Counted on 2026-12-16 (UTC) from the public replay search API.

## Method

- Endpoint: `https://replay.pokemonshowdown.com/search.json?format=gen6randombattle`.
- Pagination: `before` is the oldest `uploadtime` on the page. The next
  page is requested until the response is empty, the cursor does not
  move backward, or the request cap is hit.
- Each search hit includes `rating` (integer or null) and `uploadtime`.
  Null is an unrated game. Hits are deduplicated by replay id.
- A control request with `rating=1600` still returned 33 hits rated below 1600 (page size 51). The server did not apply that parameter. `--min-rating` is filtered locally, and unrated replays are skipped when it is set.
- Requests are throttled to at most 1 per second, with a descriptive
  User-Agent and retries on HTTP 429 and 5xx.
- This run made 200 HTTP requests against a cap of 200. Extra retry attempts: 0.
- Replays counted: 10149.
- Pages whose oldest timestamp was shared by more than one hit: 0. A shared timestamp can skip a replay
  with that same timestamp that did not fit on the page.
- Search rows include a `password` field. Values are not stored. Non-null passwords on counted pages: 0.
- Replay id prefixes: `main` 10049, `smogtours-` 93, `rom-` 7.
- Usernames are not recorded in this document.
- Full replays (`/<id>.json`) were not downloaded for this count.
- The request cap was hit while pages were still non-empty, so this is a recent prefix of the public log, not the whole archive.

## Span

Newest upload 2026-12-16 18:10:04 UTC. Oldest upload 2026-05-09 23:37:02 UTC.

## Counts by rating

| Bucket | Replays |
| --- | ---: |
| unrated | 3415 |
| below 1000 | 0 |
| 1000-1099 | 1703 |
| 1100-1199 | 951 |
| 1200-1299 | 754 |
| 1300-1399 | 1149 |
| 1400-1499 | 1121 |
| 1500-1599 | 827 |
| 1600-1699 | 213 |
| 1700-1799 | 16 |
| 1800 and above | 0 |
| **total** | **10149** |

Unrated replays are excluded from the threshold rows.

## Thresholds

These cut points are the ones in the design doc (behavior-cloning
floor, competitive ladder, strong ladder). They are counts inside
this probe, not a claim that a bot has reached them.

| Threshold | Replays at or above |
| --- | ---: |
| 1500 | 1056 |
| 1550 | 576 |
| 1640 | 99 |
