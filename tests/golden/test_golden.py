"""Parité sur les golden files (AC-09)."""

from __future__ import annotations

from pathlib import Path

import pytest

from floodguard_risk import load_config
from sim.golden import GOLDEN_DIR, check_golden_file

FILES = sorted(GOLDEN_DIR.glob("*.json"))


def test_golden_files_present() -> None:
    assert len(FILES) >= 16


@pytest.mark.parametrize("path", FILES, ids=[p.stem for p in FILES])
def test_golden_parity(path: Path) -> None:
    ok, total, bad = check_golden_file(path, load_config())
    assert ok == total, f"{path.name} : pas non conformes {bad[:10]}"
