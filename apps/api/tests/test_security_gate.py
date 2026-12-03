"""The scanner gate for generated code (brief sections 8 and 12). Covers NFR-10.

The golden run puts every design through sandbox/pipeline.sh. These checks keep that gate
strict in CI: high and critical findings fail the run, and every exception carries its reason.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TEMPLATES = ROOT / "packages" / "catalog" / "templates"


def test_the_pipeline_fails_on_high_and_critical_findings() -> None:
    script = (ROOT / "sandbox" / "pipeline.sh").read_text("utf-8")
    assert re.search(r"trivy config .*--severity HIGH,CRITICAL --exit-code 1", script)
    assert "step checkov checkov" in script and "soft-fail" not in script
    assert "step policy policy" in script  # the brief's own rules, as conftest policies


def test_every_scanner_exception_records_a_reason() -> None:
    pattern = re.compile(r"#\s*(checkov:skip=\S+?:|trivy:ignore:\S+)(.*)")
    found = 0
    missing = []
    for path in TEMPLATES.rglob("*"):
        if not path.is_file() or path.suffix not in {".tf", ".j2", ".tftpl", ".hcl"}:
            continue
        for number, line in enumerate(path.read_text("utf-8").splitlines(), 1):
            if match := pattern.search(line):
                found += 1
                if len(match.group(2).strip()) < 10:
                    missing.append(f"{path.relative_to(ROOT)}:{number}")
    assert found
    assert missing == []
