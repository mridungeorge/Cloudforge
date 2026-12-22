"""Snapshot tests for generated files (brief section 22).

After an intended change, refresh with `python tasks.py snapshots` and review the diff.
"""

import json
from pathlib import Path

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.models import NEUTRAL_KINDS, PROVIDER_SERVICE
from cloudforge.generate.snapshot import CASES, DESIGNS, SNAPSHOTS, render, snapshot_name


@pytest.mark.parametrize(("cloud", "path"), CASES, ids=[snapshot_name(*c) for c in CASES])
def test_output_matches_snapshot(cloud: str, path: Path, catalog: Catalog) -> None:
    expected = (SNAPSHOTS / f"{snapshot_name(cloud, path)}.txt").read_text("utf-8")
    assert render(path, catalog, cloud) == expected


def test_designs_cover_all_kinds() -> None:
    used = {n["kind"] for p in DESIGNS for n in json.loads(p.read_text("utf-8"))["nodes"]}
    assert used == NEUTRAL_KINDS - {PROVIDER_SERVICE}  # it generates nothing
