"""The package skeleton imports, and unfinished entry points say when they land."""

from __future__ import annotations

import importlib

import pytest

from geonbubot import __version__
from geonbubot.belief.posterior import update_posterior
from geonbubot.data.replays import fetch_replays
from geonbubot.eval.arena import run_match
from geonbubot.ladder.session import play_ladder
from geonbubot.models.policy import policy_logits
from geonbubot.search.duct import search

_PACKAGES = (
    "geonbubot.agent",
    "geonbubot.belief",
    "geonbubot.search",
    "geonbubot.models",
    "geonbubot.data",
    "geonbubot.train",
    "geonbubot.eval",
    "geonbubot.ladder",
)


def test_version_matches_project_metadata() -> None:
    assert __version__ == "0.0.1"


@pytest.mark.parametrize("name", _PACKAGES)
def test_subpackages_import(name: str) -> None:
    importlib.import_module(name)


@pytest.mark.parametrize(
    ("fn", "milestone"),
    [
        (update_posterior, "S3"),
        (search, "S8"),
        (policy_logits, "S6"),
        (fetch_replays, "S2"),
        (run_match, "S4"),
        (play_ladder, "S12"),
    ],
)
def test_stubs_name_their_milestone(fn: object, milestone: str) -> None:
    assert callable(fn)
    with pytest.raises(NotImplementedError, match=milestone):
        fn()
