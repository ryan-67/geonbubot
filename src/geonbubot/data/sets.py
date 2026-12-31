"""Pinned gen6randombattle sets and occurrence stats.

The hourly files are published at data.pkmn.cc (pkmn/randbats). Verified shape
on 2026-12-16:

* ``sets`` species objects have ``level``, ``abilities`` (list), optional
  ``items``, ``roles``, and optional partial ``evs`` / ``ivs``.
* A role has ``abilities``, ``moves``, and optional ``items``, ``evs``, ``ivs``.
  Six roles omit ``items`` (itemless sets such as Acrobatics users).
* ``stats`` uses the same fields, but abilities, items, and moves are
  name-to-weight maps. Each role has a ``weight``. There is no species-level
  weight; role weights are the occurrence prior.
* Partial spreads list only the stats the generator called out (often ``atk``,
  ``hp``, ``spe`` for EVs and a few IVs). Missing stats are unspecified, not zero.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from geonbubot.data.http import HttpError, PoliteClient
from geonbubot.formats import BATTLE_FORMAT

SETS_URL = "https://data.pkmn.cc/randbats/gen6randombattle.json"
STATS_URL = "https://data.pkmn.cc/randbats/stats/gen6randombattle.json"
FULL_URL = "https://data.pkmn.cc/randbats/full/gen6randombattle.json"

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_PIN_FILES = frozenset({"sets.json", "stats.json", "full.json"})
_SPECIES_KEYS = frozenset({"level", "abilities", "items", "roles", "evs", "ivs"})
_ROLE_SET_KEYS = frozenset({"abilities", "items", "moves", "evs", "ivs"})
_ROLE_STAT_KEYS = frozenset({"weight", "abilities", "items", "moves", "evs", "ivs"})
_STAT_FIELDS = {
    "hp": "hp",
    "atk": "atk",
    "def": "defense",
    "spa": "spa",
    "spd": "spd",
    "spe": "spe",
}


class SetDataError(ValueError):
    """The randbats JSON or its manifest does not match the expected shape."""


def normalize_name(name: str) -> str:
    """Compare Showdown ids and display names on the same key."""
    return "".join(char for char in name.casefold() if char.isalnum())


@dataclass(frozen=True)
class FullSet:
    """One joint outcome of the Gen 6 team generator, with its sample count."""

    level: int
    item: str
    ability: str
    moves: tuple[str, ...]
    role: str
    count: int
    species: str = ""


@dataclass(frozen=True)
class StatSpread:
    """Partial EV or IV spread. ``None`` means the source omitted that stat."""

    hp: int | None = None
    atk: int | None = None
    defense: int | None = None
    spa: int | None = None
    spd: int | None = None
    spe: int | None = None


@dataclass(frozen=True)
class WeightedOption:
    """One ability, item, or move and its occurrence weight."""

    name: str
    weight: float


@dataclass(frozen=True)
class RoleSet:
    """Movepool for one role. ``items`` is empty when the role is itemless."""

    role: str
    abilities: tuple[str, ...]
    items: tuple[str, ...]
    moves: tuple[str, ...]
    evs: StatSpread
    ivs: StatSpread


@dataclass(frozen=True)
class SpeciesSet:
    """Possible sets for one species or forme, without occurrence weights."""

    species: str
    level: int
    abilities: tuple[str, ...]
    items: tuple[str, ...]
    roles: tuple[RoleSet, ...]
    evs: StatSpread
    ivs: StatSpread


@dataclass(frozen=True)
class RoleStats:
    """Occurrence weights for one role. ``weight`` is the role's share of the species."""

    role: str
    weight: float
    abilities: tuple[WeightedOption, ...]
    items: tuple[WeightedOption, ...]
    moves: tuple[WeightedOption, ...]
    evs: StatSpread
    ivs: StatSpread


@dataclass(frozen=True)
class SpeciesStats:
    """Occurrence weights for one species. Role weights are the species prior."""

    species: str
    level: int
    abilities: tuple[WeightedOption, ...]
    items: tuple[WeightedOption, ...]
    roles: tuple[RoleStats, ...]
    evs: StatSpread
    ivs: StatSpread


@dataclass(frozen=True)
class FilePin:
    """Hash and source URL for one pinned JSON file."""

    url: str
    sha256: str
    byte_count: int
    filename: str


@dataclass(frozen=True)
class SnapshotManifest:
    """Version of a pinned gen6randombattle snapshot."""

    format_id: str
    fetched_on: str
    sets: FilePin
    stats: FilePin
    species_count: int
    role_count: int
    full: FilePin | None = None


@dataclass(frozen=True)
class RandbatsSnapshot:
    """Sets and stats that share one manifest."""

    manifest: SnapshotManifest
    sets: tuple[SpeciesSet, ...]
    stats: tuple[SpeciesStats, ...]
    full: Mapping[str, tuple[FullSet, ...]] = field(default_factory=dict, hash=False)


def pinned_snapshot_dir() -> Path:
    """Find ``data/sets/gen6randombattle`` from this file or the working directory."""
    marker = Path("data") / "sets" / BATTLE_FORMAT / "manifest.json"
    seen: set[Path] = set()
    starts = (Path(__file__).resolve(), Path.cwd().resolve())
    for start in starts:
        for parent in (start, *start.parents):
            if parent in seen:
                continue
            seen.add(parent)
            candidate = parent / marker
            if candidate.is_file():
                return candidate.parent
    raise FileNotFoundError(
        "Pinned gen6randombattle snapshot not found. From the repository root, "
        "run `geonbubot fetch-sets`."
    )


def parse_sets(payload: object) -> tuple[SpeciesSet, ...]:
    """Parse the sets JSON object into species records."""
    return tuple(_parse_species_set(name, raw) for name, raw in _species_object(payload).items())


def parse_stats(payload: object) -> tuple[SpeciesStats, ...]:
    """Parse the stats JSON object into weighted species records."""
    return tuple(_parse_species_stats(name, raw) for name, raw in _species_object(payload).items())


def parse_full_sets(
    payload: object, sets: tuple[SpeciesSet, ...]
) -> dict[str, tuple[FullSet, ...]]:
    """Check the publisher's complete sets against the pinned role pools."""
    raw = _species_object(payload)
    species = {normalize_name(s.species): s for s in sets}
    if raw.keys() != species.keys():
        raise SetDataError("Full sets and roles list different species.")
    result: dict[str, tuple[FullSet, ...]] = {}
    for key, mon in species.items():
        rows = _string_key_dict(raw[key], where=key)
        if not rows:
            raise SetDataError(f"No full sets for {key}.")
        pools = [
            (
                r.role,
                set(map(normalize_name, r.items)) or {""},
                set(map(normalize_name, r.abilities)),
                set(map(normalize_name, r.moves)),
            )
            for r in mon.roles
        ]
        options = []
        for line, count in rows.items():
            if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
                raise SetDataError(f"Invalid full set count for {key}.")
            parts = line.split(",")
            if len(parts) != (4 if key == "ditto" else 7) or parts[0] != str(mon.level):
                raise SetDataError(f"Invalid full set length or level for {key}.")
            _, item, ability, *moves = parts
            # A tuple may fit multiple roles. Count it once. Only the spread
            # needs a role label, and the actual moves determine zero Attack.
            role = next(
                (
                    label
                    for label, items, abilities, pool in pools
                    if item in items and ability in abilities and set(moves) <= pool
                ),
                None,
            )
            if role is None:
                raise SetDataError(f"No compatible role for a full set of {key}.")
            if len(set(moves)) != len(moves):
                raise SetDataError(f"Duplicate move in a full set of {key}.")
            options.append(FullSet(mon.level, item, ability, tuple(moves), role, count, key))
        result[key] = tuple(options)
    return result


def load_sets(path: Path | None = None) -> RandbatsSnapshot:
    """Load the pinned snapshot and check it against the manifest hashes."""
    directory = path if path is not None else pinned_snapshot_dir()
    manifest = _read_manifest(directory / "manifest.json")
    sets_payload = _load_json_bytes(_read_pin(directory, manifest.sets))
    stats_payload = _load_json_bytes(_read_pin(directory, manifest.stats))
    parsed_sets = parse_sets(sets_payload)
    parsed_stats = parse_stats(stats_payload)
    _assert_aligned(parsed_sets, parsed_stats)
    role_count = sum(len(species.roles) for species in parsed_sets)
    if len(parsed_sets) != manifest.species_count or role_count != manifest.role_count:
        raise SetDataError("Manifest counts do not match the pinned JSON.")
    full = {}
    if manifest.full is not None:
        full = parse_full_sets(_load_json_bytes(_read_pin(directory, manifest.full)), parsed_sets)
    return RandbatsSnapshot(manifest=manifest, sets=parsed_sets, stats=parsed_stats, full=full)


def fetch_sets(
    dest: Path,
    *,
    client: PoliteClient | None = None,
    fetched_on: str | None = None,
    sets_url: str = SETS_URL,
    stats_url: str = STATS_URL,
    full_url: str | None = None,
) -> SnapshotManifest:
    """Download sets and stats, check the shape, and write a pinned snapshot.

    The JSON files are the response bytes, so the manifest sha256 matches the
    publisher's body. ``dest`` is the snapshot directory.
    """
    stamp = fetched_on if fetched_on is not None else datetime.now(UTC).date().isoformat()
    if _DATE.fullmatch(stamp) is None:
        raise ValueError("fetched_on must be YYYY-MM-DD.")
    http = client if client is not None else PoliteClient()
    try:
        sets_bytes = http.get_bytes(sets_url)
        stats_bytes = http.get_bytes(stats_url)
        full_bytes = http.get_bytes(full_url) if full_url is not None else None
    except HttpError as exc:
        raise SetDataError(str(exc)) from exc
    parsed_sets = parse_sets(_load_json_bytes(sets_bytes))
    parsed_stats = parse_stats(_load_json_bytes(stats_bytes))
    _assert_aligned(parsed_sets, parsed_stats)
    full_pin = None
    if full_url is not None and full_bytes is not None:
        parse_full_sets(_load_json_bytes(full_bytes), parsed_sets)
        full_pin = FilePin(
            full_url, hashlib.sha256(full_bytes).hexdigest(), len(full_bytes), "full.json"
        )
    dest.mkdir(parents=True, exist_ok=True)
    manifest = SnapshotManifest(
        format_id=BATTLE_FORMAT,
        fetched_on=stamp,
        sets=FilePin(
            url=sets_url,
            sha256=hashlib.sha256(sets_bytes).hexdigest(),
            byte_count=len(sets_bytes),
            filename="sets.json",
        ),
        stats=FilePin(
            url=stats_url,
            sha256=hashlib.sha256(stats_bytes).hexdigest(),
            byte_count=len(stats_bytes),
            filename="stats.json",
        ),
        species_count=len(parsed_sets),
        role_count=sum(len(species.roles) for species in parsed_sets),
        full=full_pin,
    )
    _atomic_bytes(dest / "sets.json", sets_bytes)
    _atomic_bytes(dest / "stats.json", stats_bytes)
    if full_bytes is not None:
        _atomic_bytes(dest / "full.json", full_bytes)
    _atomic_text(dest / "manifest.json", _manifest_json(manifest))
    return manifest


def _species_object(payload: object) -> dict[str, object]:
    raw = _string_key_dict(payload, where="snapshot")
    if not raw:
        raise SetDataError("Snapshot JSON contained no species.")
    return raw


def _parse_species_set(name: str, payload: object) -> SpeciesSet:
    raw = _object(payload, where=name, allowed=_SPECIES_KEYS)
    roles_raw = _string_key_dict(raw.get("roles"), where=f"{name}.roles")
    if not roles_raw:
        raise SetDataError(f"{name} has no roles.")
    roles = tuple(_parse_role_set(role, body, species=name) for role, body in roles_raw.items())
    return SpeciesSet(
        species=name,
        level=_level(raw.get("level"), where=name),
        abilities=_names(raw.get("abilities"), where=f"{name}.abilities", allow_empty=False),
        items=_optional_names(raw, "items", where=name),
        roles=roles,
        evs=_optional_spread(raw, "evs", where=name),
        ivs=_optional_spread(raw, "ivs", where=name),
    )


def _parse_role_set(role: str, payload: object, *, species: str) -> RoleSet:
    where = f"{species}/{role}"
    raw = _object(payload, where=where, allowed=_ROLE_SET_KEYS)
    return RoleSet(
        role=role,
        abilities=_names(raw.get("abilities"), where=f"{where}.abilities", allow_empty=False),
        items=_optional_names(raw, "items", where=where),
        moves=_names(raw.get("moves"), where=f"{where}.moves", allow_empty=False),
        evs=_optional_spread(raw, "evs", where=where),
        ivs=_optional_spread(raw, "ivs", where=where),
    )


def _parse_species_stats(name: str, payload: object) -> SpeciesStats:
    raw = _object(payload, where=name, allowed=_SPECIES_KEYS)
    roles_raw = _string_key_dict(raw.get("roles"), where=f"{name}.roles")
    if not roles_raw:
        raise SetDataError(f"{name} has no roles.")
    roles = tuple(_parse_role_stats(role, body, species=name) for role, body in roles_raw.items())
    return SpeciesStats(
        species=name,
        level=_level(raw.get("level"), where=name),
        abilities=_weights(raw.get("abilities"), where=f"{name}.abilities", allow_empty=False),
        items=_optional_weights(raw, "items", where=name),
        roles=roles,
        evs=_optional_spread(raw, "evs", where=name),
        ivs=_optional_spread(raw, "ivs", where=name),
    )


def _parse_role_stats(role: str, payload: object, *, species: str) -> RoleStats:
    where = f"{species}/{role}"
    raw = _object(payload, where=where, allowed=_ROLE_STAT_KEYS)
    if "weight" not in raw:
        raise SetDataError(f"{where} is missing a role weight.")
    return RoleStats(
        role=role,
        weight=_weight(raw.get("weight"), where=f"{where}.weight"),
        abilities=_weights(raw.get("abilities"), where=f"{where}.abilities", allow_empty=False),
        items=_optional_weights(raw, "items", where=where),
        moves=_weights(raw.get("moves"), where=f"{where}.moves", allow_empty=False),
        evs=_optional_spread(raw, "evs", where=where),
        ivs=_optional_spread(raw, "ivs", where=where),
    )


def _assert_aligned(sets: tuple[SpeciesSet, ...], stats: tuple[SpeciesStats, ...]) -> None:
    if tuple(species.species for species in sets) != tuple(species.species for species in stats):
        raise SetDataError("Sets and stats do not list the same species in the same order.")
    for species_set, species_stats in zip(sets, stats, strict=True):
        where = species_set.species
        if species_set.level != species_stats.level:
            raise SetDataError(f"{where} level does not match between sets and stats.")
        if species_set.evs != species_stats.evs or species_set.ivs != species_stats.ivs:
            raise SetDataError(f"{where} spread does not match between sets and stats.")
        _same_members(species_set.abilities, species_stats.abilities, where=f"{where}.abilities")
        _same_members(species_set.items, species_stats.items, where=f"{where}.items")
        set_roles = {role.role: role for role in species_set.roles}
        stat_roles = {role.role: role for role in species_stats.roles}
        if set(set_roles) != set(stat_roles):
            raise SetDataError(f"{where} roles do not match between sets and stats.")
        for name, role_set in set_roles.items():
            role_stats = stat_roles[name]
            role_where = f"{where}/{name}"
            if role_set.evs != role_stats.evs or role_set.ivs != role_stats.ivs:
                raise SetDataError(f"{role_where} spread does not match between sets and stats.")
            _same_members(role_set.abilities, role_stats.abilities, where=f"{role_where}.abilities")
            _same_members(role_set.items, role_stats.items, where=f"{role_where}.items")
            _same_members(role_set.moves, role_stats.moves, where=f"{role_where}.moves")


def _same_members(
    names: tuple[str, ...],
    weighted: tuple[WeightedOption, ...],
    *,
    where: str,
) -> None:
    if set(names) != {item.name for item in weighted}:
        raise SetDataError(f"{where} does not match between sets and stats.")


def _object(payload: object, *, where: str, allowed: frozenset[str]) -> dict[str, object]:
    raw = _string_key_dict(payload, where=where)
    extra = sorted(set(raw) - allowed)
    if extra:
        joined = ", ".join(extra)
        raise SetDataError(f"Unexpected field(s) at {where}: {joined}.")
    return raw


def _string_key_dict(payload: object, *, where: str) -> dict[str, object]:
    if not isinstance(payload, dict):
        raise SetDataError(f"{where} must be an object.")
    parsed: dict[str, object] = {}
    for key, value in payload.items():
        if not isinstance(key, str) or not key:
            raise SetDataError(f"{where} has an empty or non-string key.")
        parsed[key] = value
    return parsed


def _names(payload: object, *, where: str, allow_empty: bool) -> tuple[str, ...]:
    if not isinstance(payload, list):
        raise SetDataError(f"{where} must be a list.")
    names: list[str] = []
    for item in payload:
        if not isinstance(item, str) or not item:
            raise SetDataError(f"{where} must be a list of names.")
        names.append(item)
    if len(set(names)) != len(names):
        raise SetDataError(f"{where} contains a duplicate.")
    if not names and not allow_empty:
        raise SetDataError(f"{where} is empty.")
    return tuple(names)


def _optional_names(raw: dict[str, object], key: str, *, where: str) -> tuple[str, ...]:
    if key not in raw:
        return ()
    return _names(raw[key], where=f"{where}.{key}", allow_empty=True)


def _weights(payload: object, *, where: str, allow_empty: bool) -> tuple[WeightedOption, ...]:
    raw = _string_key_dict(payload, where=where)
    options = tuple(
        WeightedOption(name=name, weight=_weight(value, where=f"{where}.{name}"))
        for name, value in raw.items()
    )
    if not options and not allow_empty:
        raise SetDataError(f"{where} is empty.")
    return options


def _optional_weights(
    raw: dict[str, object],
    key: str,
    *,
    where: str,
) -> tuple[WeightedOption, ...]:
    if key not in raw:
        return ()
    return _weights(raw[key], where=f"{where}.{key}", allow_empty=True)


def _weight(payload: object, *, where: str) -> float:
    if isinstance(payload, bool) or not isinstance(payload, int | float):
        raise SetDataError(f"{where} must be a number.")
    weight = float(payload)
    if not math.isfinite(weight) or weight < 0:
        raise SetDataError(f"{where} must be a finite weight >= 0.")
    return weight


def _level(payload: object, *, where: str) -> int:
    if isinstance(payload, bool) or not isinstance(payload, int) or not 1 <= payload <= 100:
        raise SetDataError(f"{where} level must be an integer from 1 to 100.")
    return payload


def _optional_spread(raw: dict[str, object], key: str, *, where: str) -> StatSpread:
    if key not in raw:
        return StatSpread()
    return _spread(raw[key], where=f"{where}.{key}")


def _spread(payload: object, *, where: str) -> StatSpread:
    raw = _string_key_dict(payload, where=where)
    values: dict[str, int] = {}
    for key, item in raw.items():
        field = _STAT_FIELDS.get(key)
        if field is None:
            raise SetDataError(f"Unknown stat {key} at {where}.")
        if isinstance(item, bool) or not isinstance(item, int):
            raise SetDataError(f"Stat {key} at {where} must be an integer.")
        values[field] = item
    return StatSpread(**values)


def _load_json_bytes(data: bytes) -> object:
    try:
        parsed: object = json.loads(data)
    except json.JSONDecodeError as exc:
        raise SetDataError("Snapshot file is not valid JSON.") from exc
    return parsed


def _read_pin(directory: Path, pin: FilePin) -> bytes:
    if pin.filename not in _PIN_FILES:
        raise SetDataError("Manifest filename is not a pinned snapshot file.")
    path = directory / pin.filename
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise SetDataError(f"Could not read {pin.filename}.") from exc
    digest = hashlib.sha256(data).hexdigest()
    if digest != pin.sha256 or len(data) != pin.byte_count:
        raise SetDataError(f"{pin.filename} does not match the manifest.")
    return data


def _read_manifest(path: Path) -> SnapshotManifest:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SetDataError("Could not read manifest.json.") from exc
    try:
        payload: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SetDataError("manifest.json is not valid JSON.") from exc
    raw = _string_key_dict(payload, where="manifest")
    allowed = {"format", "fetched_on", "sets", "stats", "species_count", "role_count"}
    if set(raw) - allowed - {"full"} or not allowed <= set(raw):
        raise SetDataError("manifest.json is missing a field or has an unexpected one.")
    format_id = raw["format"]
    fetched_raw = raw["fetched_on"]
    if (
        format_id != BATTLE_FORMAT
        or not isinstance(fetched_raw, str)
        or _DATE.fullmatch(fetched_raw) is None
    ):
        raise SetDataError("manifest.json has a bad format or fetch date.")
    fetched_on = fetched_raw
    species_count = raw["species_count"]
    role_count = raw["role_count"]
    if (
        isinstance(species_count, bool)
        or not isinstance(species_count, int)
        or isinstance(role_count, bool)
        or not isinstance(role_count, int)
        or species_count < 1
        or role_count < 1
    ):
        raise SetDataError("manifest.json counts must be positive integers.")
    return SnapshotManifest(
        format_id=format_id,
        fetched_on=fetched_on,
        sets=_read_file_pin(raw["sets"], filename="sets.json"),
        stats=_read_file_pin(raw["stats"], filename="stats.json"),
        full=_read_file_pin(raw["full"], filename="full.json") if "full" in raw else None,
        species_count=species_count,
        role_count=role_count,
    )


def _read_file_pin(payload: object, *, filename: str) -> FilePin:
    raw = _string_key_dict(payload, where=f"manifest.{filename}")
    allowed = {"url", "sha256", "bytes", "filename"}
    if set(raw) != allowed:
        raise SetDataError(f"manifest {filename} pin is incomplete.")
    url = raw["url"]
    digest = raw["sha256"]
    byte_count = raw["bytes"]
    pinned_name = raw["filename"]
    if (
        not isinstance(url, str)
        or not url.startswith("https://data.pkmn.cc/randbats/")
        or not isinstance(digest, str)
        or _SHA256.fullmatch(digest) is None
        or isinstance(byte_count, bool)
        or not isinstance(byte_count, int)
        or byte_count < 1
        or pinned_name != filename
    ):
        raise SetDataError(f"manifest {filename} pin has a bad url, hash, or size.")
    return FilePin(url=url, sha256=digest, byte_count=byte_count, filename=filename)


def _manifest_json(manifest: SnapshotManifest) -> str:
    payload = {
        "format": manifest.format_id,
        "fetched_on": manifest.fetched_on,
        "species_count": manifest.species_count,
        "role_count": manifest.role_count,
        "sets": _pin_json(manifest.sets),
        "stats": _pin_json(manifest.stats),
    }
    if manifest.full is not None:
        payload["full"] = _pin_json(manifest.full)
    return json.dumps(payload, indent=2) + "\n"


def _pin_json(pin: FilePin) -> dict[str, object]:
    return {
        "url": pin.url,
        "sha256": pin.sha256,
        "bytes": pin.byte_count,
        "filename": pin.filename,
    }


def _atomic_bytes(path: Path, data: bytes) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(path)


def _atomic_text(path: Path, text: str) -> None:
    _atomic_bytes(path, text.encode("utf-8"))
