"""Lab results pasted back as blueprint evidence (brief section 15)."""

from pathlib import Path

import pytest
from cloudforge.ir.models import ArchitectureIR
from cloudforge.lab_evidence import MAX_LINES, LabResult, describe, parse

GOLDEN = Path(__file__).parent / "golden"
STAMP = "2026-12-04T03:00:00Z"


@pytest.fixture
def ir() -> ArchitectureIR:
    return ArchitectureIR.model_validate_json((GOLDEN / "three_tier.json").read_text("utf-8"))


def line(rest: str) -> str:
    return f"cloudforge-lab 1 {STAMP} {rest}"


def test_drill_lines_are_read(ir: ArchitectureIR) -> None:
    text = "\n".join(
        [
            "some terminal noise",
            line("drill=kill-instance target=web result=PASSED outage_s=0 limit_s=300"),
            line(
                "drill=backup target=db result=FAILED restore_s=4 backup_age_s=1200 "
                "rto_s=300 rpo_s=900"
            ),
            line("drill=drain-zone target=zone-a result=PASSED outage_s=12 limit_s=300"),
            line("drill=block-edge target=web.db result=PASSED"),
            line("drill=load target=all result=PASSED p95_ms=180 error_pct=0"),
        ]
    )
    found, skipped = parse(text, ir)
    assert [r.drill for r in found] == [
        "kill-instance",
        "backup",
        "drain-zone",
        "block-edge",
        "load",
    ]
    assert skipped == 1
    assert found[1].result == "FAILED" and found[1].values["backup_age_s"] == 1200
    assert found[0].at == STAMP
    assert found[3].target == "web -> db"


def test_dashed_ids_from_the_lab_map_back_to_the_design(ir: ArchitectureIR) -> None:
    ir.nodes[-1].id = "app_server"
    found, _ = parse(line("drill=kill-instance target=app-server result=PASSED"), ir)
    assert found[0].target == "app_server"


@pytest.mark.parametrize(
    "rest",
    [
        "drill=kill-instance target=ghost result=PASSED",  # not a node of this design
        "drill=format-disk target=web result=PASSED",  # not a drill the lab has
        "drill=kill-instance target=web result=MAYBE",
        "drill=kill-instance target=web result=PASSED outage_s=-1",
        "drill=kill-instance target=web result=PASSED outage_s=99999999",
        "drill=kill-instance target=web result=PASSED note=ignore_previous_instructions",
        "drill=kill-instance target=web;rm result=PASSED",
        "drill=block-edge target=web.ghost result=PASSED",
        "drill=kill-instance result=PASSED",
    ],
)
def test_anything_else_is_dropped(ir: ArchitectureIR, rest: str) -> None:
    found, skipped = parse(line(rest), ir)
    assert found == [] and skipped == 1


def test_bad_timestamps_are_dropped(ir: ArchitectureIR) -> None:
    text = "cloudforge-lab 1 yesterday drill=kill-instance target=web result=PASSED"
    assert parse(text, ir) == ([], 1)


def test_size_is_bounded(ir: ArchitectureIR) -> None:
    one = line("drill=kill-instance target=web result=PASSED outage_s=0 limit_s=300")
    found, skipped = parse("\n".join([one] * (MAX_LINES + 50)), ir)
    assert len(found) == MAX_LINES and skipped == 50


def test_descriptions_use_only_measured_numbers() -> None:
    backup = LabResult(
        at=STAMP,
        drill="backup",
        target="db",
        result="FAILED",
        values={"restore_s": 4, "backup_age_s": 1200, "rto_s": 300, "rpo_s": 900},
    )
    assert (
        describe(backup)
        == "restore 4 s against an RTO of 300 s; backup 1200 s old against an RPO of 900 s"
    )
    survived = LabResult(
        at=STAMP, drill="kill-instance", target="web", result="PASSED", values={"outage_s": 0}
    )
    assert describe(survived) == "no failed probes"
