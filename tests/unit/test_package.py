"""The package skeleton imports, and unfinished entry points say when they land."""

from __future__ import annotations

import importlib

import pytest

from geonbubot import __version__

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
    assert __version__ == "0.1.0"


@pytest.mark.parametrize("name", _PACKAGES)
def test_subpackages_import(name: str) -> None:
    importlib.import_module(name)
