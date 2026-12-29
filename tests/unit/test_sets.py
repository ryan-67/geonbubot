"""Offline parsing of the gen6randombattle set snapshot."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from geonbubot.belief.prior import load_prior
from geonbubot.data.http import HttpResponse, PoliteClient
from geonbubot.data.sets import (
    FULL_URL,
    SETS_URL,
    STATS_URL,
    SetDataError,
    fetch_sets,
    load_sets,
    parse_full_sets,
    parse_sets,
    parse_stats,
)
from geonbubot.formats import BATTLE_FORMAT

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "randbats"


class _Clock:
    def monotonic(self) -> float:
        return 0.0

    def sleep(self, seconds: float) -> None:
        return None


class _Transport:
    def __init__(self, bodies: dict[str, bytes]) -> None:
        self._bodies = bodies
        self.calls: list[str] = []

    def get(self, url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        self.calls.append(url)
        return HttpResponse(status=200, headers={}, body=self._bodies[url])


def _fixture_bytes() -> tuple[bytes, bytes]:
    return (FIXTURE / "sets.json").read_bytes(), (FIXTURE / "stats.json").read_bytes()


def test_fixture_parses_roles_weights_and_itemless_sets() -> None:
    sets_bytes, stats_bytes = _fixture_bytes()
    sets = parse_sets(json.loads(sets_bytes))
    stats = parse_stats(json.loads(stats_bytes))
    by_name = {species.species: species for species in sets}
    archeops = by_name["Archeops"]
    assert archeops.items == ()
    assert archeops.roles[0].items == ()
    assert archeops.roles[0].moves[0] == "Acrobatics"
    wormadam = by_name["Wormadam"]
    assert wormadam.evs.atk == 0
    assert wormadam.roles[0].ivs.spa == 30
    assert wormadam.roles[0].ivs.defense is None
    arbok = next(species for species in stats if species.species == "Arbok")
    assert arbok.roles[0].weight == 0.5084
    assert arbok.roles[0].abilities[0].weight == 1.0
    assert {role.role for role in by_name["Arbok"].roles} == {"Bulky Setup", "Setup Sweeper"}
    assert len(sets) == 4


def test_fetch_sets_pins_bytes_and_reloads_offline(tmp_path: Path) -> None:
    sets_bytes, stats_bytes = _fixture_bytes()
    transport = _Transport({SETS_URL: sets_bytes, STATS_URL: stats_bytes})
    client = PoliteClient(transport=transport, clock=_Clock(), min_interval=0)
    manifest = fetch_sets(tmp_path, client=client, fetched_on="2026-12-16")
    assert manifest.species_count == 4
    assert manifest.role_count == 5
    assert manifest.format_id == BATTLE_FORMAT
    assert (tmp_path / "sets.json").read_bytes() == sets_bytes
    snapshot = load_sets(tmp_path)
    assert snapshot.manifest.sets.sha256 == manifest.sets.sha256
    assert snapshot.manifest.fetched_on == "2026-12-16"
    assert len(snapshot.stats) == 4
    assert not snapshot.full
    assert load_prior(tmp_path).manifest.role_count == 5


def test_full_sets_are_joint_checked_and_hash_pinned(tmp_path: Path) -> None:
    sets, stats = _fixture_bytes()
    full = {
        "pineco": {"88,leftovers,sturdy,protect,rapidspin,spikes,toxic": 7},
        "arbok": {"89,lifeorb,intimidate,aquatail,coil,earthquake,gunkshot": 3},
        "archeops": {"82,,defeatist,acrobatics,earthquake,stoneedge,uturn": 2},
        "wormadam": {"100,leftovers,anticipation,gigadrain,hiddenpowerground,protect,toxic": 1},
    }
    transport = _Transport({SETS_URL: sets, STATS_URL: stats, FULL_URL: json.dumps(full).encode()})
    client = PoliteClient(transport=transport, clock=_Clock(), min_interval=0)
    fetch_sets(tmp_path, client=client, full_url=FULL_URL)
    snapshot = load_sets(tmp_path)
    assert snapshot.full["archeops"][0].item == ""
    assert snapshot.full["arbok"][0].role == "Setup Sweeper"
    assert snapshot.full["pineco"][0].count == 7
    (tmp_path / "full.json").write_bytes(b"{}")
    with pytest.raises(SetDataError, match=r"full\.json does not match"):
        load_sets(tmp_path)

    row = next(iter(full["arbok"]))
    for invalid in (
        {row: 0},
        {row: True},
        {row.replace("89", "80"): 1},
        {row.replace("lifeorb", "blacksludge"): 1},
        {row.replace("coil", "earthquake"): 1},
    ):
        with pytest.raises(SetDataError):
            parse_full_sets({**full, "arbok": invalid}, snapshot.sets)


def test_load_sets_rejects_a_tampered_file(tmp_path: Path) -> None:
    sets_bytes, stats_bytes = _fixture_bytes()
    client = PoliteClient(
        transport=_Transport({SETS_URL: sets_bytes, STATS_URL: stats_bytes}),
        clock=_Clock(),
        min_interval=0,
    )
    fetch_sets(tmp_path, client=client, fetched_on="2026-12-16")
    (tmp_path / "sets.json").write_bytes(b"{}\n")
    with pytest.raises(SetDataError, match="does not match"):
        load_sets(tmp_path)


def test_unknown_stat_and_missing_level_are_errors() -> None:
    species: dict[str, object] = {
        "level": 80,
        "abilities": ["Sturdy"],
        "roles": {
            "Bulky Support": {
                "abilities": ["Sturdy"],
                "moves": ["Tackle"],
            }
        },
    }
    bad_stat = dict(species)
    bad_stat["evs"] = {"speed": 4}
    with pytest.raises(SetDataError, match="Unknown stat"):
        parse_sets({"Pineco": bad_stat})
    missing_level = dict(species)
    del missing_level["level"]
    with pytest.raises(SetDataError, match="level"):
        parse_sets({"Pineco": missing_level})


def test_pinned_snapshot_matches_its_manifest() -> None:
    snapshot = load_sets()
    assert snapshot.manifest.format_id == BATTLE_FORMAT
    assert snapshot.manifest.species_count == len(snapshot.sets)
    assert snapshot.manifest.species_count >= 400
    role_count = sum(len(species.roles) for species in snapshot.sets)
    assert snapshot.manifest.role_count == role_count
    for species in snapshot.stats:
        total = sum(role.weight for role in species.roles)
        assert abs(total - 1.0) < 1e-3
        for role in species.roles:
            assert 0 <= role.weight <= 1
            for option in (*role.abilities, *role.items, *role.moves):
                assert 0 <= option.weight <= 1
