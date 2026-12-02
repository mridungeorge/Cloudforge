"""Snapshot tests for generated files (brief section 22).

After an intended change, refresh with `python tasks.py snapshots` and review the diff.
"""

import json
from pathlib import Path

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.models import NEUTRAL_KINDS
from cloudforge.generate.snapshot import DESIGNS, SNAPSHOTS, render


@pytest.mark.parametrize("path", DESIGNS, ids=lambda p: p.stem)
def test_output_matches_snapshot(path: Path, catalog: Catalog) -> None:
    expected = (SNAPSHOTS / f"{path.stem}.txt").read_text("utf-8")
    assert render(path, catalog) == expected


def test_designs_cover_all_kinds() -> None:
    used = {n["kind"] for p in DESIGNS for n in json.loads(p.read_text("utf-8"))["nodes"]}
    assert used == NEUTRAL_KINDS
