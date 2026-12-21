"""CloudForge's design of its own Google Cloud deployment (NFR-05). Every figure in the deployment
review comes from the engines, and the Terraform that runs the trial does what the design says."""

import json
import re

from cloudforge.catalog.loader import Catalog
from cloudforge.deployment_review import FOLDER, files, load
from cloudforge.deps import ROOT
from cloudforge.ir.validate import validate_graph

TERRAFORM = ROOT / "deploy" / "gcp" / "terraform"


def test_the_committed_deployment_review_matches_the_engines(catalog: Catalog) -> None:
    for name, text in files(catalog).items():
        committed = (FOLDER / name).read_text(encoding="utf-8")
        assert committed == text, f"{name} is stale: run `python tasks.py snapshots`"


def test_the_self_design_is_a_valid_design(catalog: Catalog) -> None:
    assert validate_graph(load(), catalog) == []


def test_every_review_finding_is_answered_in_the_deployment_review() -> None:
    figures = json.loads((FOLDER / "figures.json").read_text(encoding="utf-8"))
    answers = (FOLDER / "README.md").read_text(encoding="utf-8")
    missing = [f["id"] for f in figures["findings"] if f"| {f['id']} |" not in answers]
    assert missing == [], f"findings with no answer in docs/architecture/README.md: {missing}"


def test_the_figures_quoted_in_the_deployment_review_are_the_engines() -> None:
    figures = json.loads((FOLDER / "figures.json").read_text(encoding="utf-8"))
    text = (FOLDER / "README.md").read_text(encoding="utf-8")
    pct = figures["availability_pct"]
    quoted = [f"{pct}%" if pct else "Unknown", f"{float(figures['target_pct'])}%"]
    quoted += [f"US${c['on_demand_usd']}" for c in figures["compare_usd_month"].values()]
    assert [q for q in quoted if q not in text] == []


def test_the_terraform_keeps_what_the_design_promises() -> None:
    nodes = {node.id: node for node in load().nodes}
    vm = (TERRAFORM / "vm.tf").read_text(encoding="utf-8")
    observability = (TERRAFORM / "observability.tf").read_text(encoding="utf-8")
    database = (TERRAFORM / "database.tf").read_text(encoding="utf-8")
    backups = re.search(r"retained_backups\s*=\s*(\d+)", database)
    assert backups and int(backups[1]) == nodes["db_backup"].props["retention_days"]
    assert int(backups[1]) == nodes["db"].props["backup_retention_days"]
    assert "ZONAL" in database and nodes["db"].props["multi_zone"] is False
    snapshots = re.search(r"max_retention_days\s*=\s*(\d+)", vm)
    logs = re.search(r'bucket_id\s*=\s*"_Default"\s*\n\s*retention_days\s*=\s*(\d+)', observability)
    assert snapshots and int(snapshots[1]) == nodes["backup"].props["retention_days"]
    assert "daily_schedule" in vm and nodes["backup"].props["frequency"] == "daily"
    assert logs and int(logs[1]) == nodes["ops"].props["log_retention_days"]
