"""Every requirement in section 19 has a test or a record, and the matrix is current."""

from pathlib import Path

from cloudforge.traceability import records, render, requirements, rows

ROOT = Path(__file__).resolve().parents[3]


def test_the_register_is_read_in_full() -> None:
    ids = requirements(ROOT)
    assert [i for i in ids if i.startswith("FR")] == [f"FR-{n:02}" for n in range(1, 23)]
    assert [i for i in ids if i.startswith("NFR")] == [f"NFR-{n:02}" for n in range(1, 19)]


def test_every_requirement_has_a_test_or_a_record() -> None:
    assert [r.id for r in rows(ROOT) if r.state == "NOT COVERED"] == []


def test_every_record_names_a_real_requirement() -> None:
    assert set(records(ROOT)) <= set(requirements(ROOT))


def test_the_committed_matrix_is_current() -> None:
    committed = (ROOT / "docs" / "TRACEABILITY.md").read_text("utf-8")
    assert committed == render(ROOT), "run: python tasks.py trace"
