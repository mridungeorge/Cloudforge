"""Tells the scanners which checks a design accepts, with the written reason beside each
(brief section 12). Only validated check ids reach a config line; reasons stay in comments."""

from cloudforge.ir.models import ArchitectureIR

CHECKOV = "infra/.checkov.yaml"
TRIVY = "infra/.trivyignore"


def one_line(text: str) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def apply(files: dict[str, str], ir: ArchitectureIR) -> dict[str, str]:
    checkov = [s for s in ir.suppressions if s.check.startswith("CKV")]
    trivy = [s for s in ir.suppressions if not s.check.startswith("CKV")]
    if checkov:
        listed = "".join(f"  # {one_line(s.reason)}\n  - {s.check}\n" for s in checkov)
        files[CHECKOV] += f"skip-check:\n{listed}"
    if trivy:
        files[TRIVY] = "".join(f"# {one_line(s.reason)}\n{s.check}\n" for s in trivy)
    return files
