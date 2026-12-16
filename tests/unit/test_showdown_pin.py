"""The local server pin is one commit, shared by the script, Docker, and Compose."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_showdown_ref_is_a_full_commit_and_matches_the_images() -> None:
    ref = (ROOT / "config" / "showdown.ref").read_text(encoding="utf-8").strip()
    assert re.fullmatch(r"[0-9a-f]{40}", ref)
    assert f"ARG SHOWDOWN_REF={ref}" in (ROOT / "docker" / "showdown.Dockerfile").read_text(
        encoding="utf-8"
    )
    assert ref in (ROOT / "compose.yaml").read_text(encoding="utf-8")
    script = (ROOT / "scripts" / "start-showdown.sh").read_text(encoding="utf-8")
    assert "config/showdown.ref" in script
