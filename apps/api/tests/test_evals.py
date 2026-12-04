"""The eval set itself: size, coverage and that its graders can both pass and fail."""

from cloudforge.catalog.loader import Catalog
from graders import grade
from run import evaluate, load_cases, run_case

PATTERNS = {
    "three_tier_web",
    "serverless_api",
    "container_platform",
    "event_pipeline",
    "data_lake",
    "static_site",
    "hub_and_spoke",
}
PROFILES = {
    "availability_first",
    "recovery_first",
    "security_first",
    "cost_first",
    "performance_first",
    "simplicity_first",
}


def test_cases_cover_patterns_profiles_conflicts_and_edge_cases() -> None:
    # Brief section 18: 20 golden interviews at first, growing to 100.
    cases = load_cases()
    ids = {c["id"] for c in cases}
    assert 20 <= len(cases) <= 100 and len(ids) == len(cases)
    covered = {tag for case in cases for tag in case["covers"]}
    assert {f"pattern:{p}" for p in PATTERNS} <= covered
    assert {f"priority:{p}" for p in PROFILES} <= covered
    assert "conflict" in covered  # contradictory answers
    # The other edge cases the brief names: empty answers, a very long pasted brief, a
    # non-English brief and a service outside the catalog.
    assert {"empty_answers", "long_pasted_brief", "non_english", "outside_catalog"} <= ids


def test_every_reference_solution_passes_its_graders() -> None:
    report = evaluate(live=False)
    assert [c for c in report["cases"] if c["failures"]] == []


def test_graders_fail_a_wrong_design(catalog: Catalog) -> None:
    cases = {c["id"]: c for c in load_cases()}
    outcome = run_case(cases["docs_static"], catalog, None)
    assert grade(cases["orders_serverless"]["expect"], outcome, catalog)
    assert grade({"no_design": True}, outcome, catalog) == ["designed before asking"]
    assert grade({"nonsense": 1}, outcome, catalog) == ["unknown expectation 'nonsense'"]
