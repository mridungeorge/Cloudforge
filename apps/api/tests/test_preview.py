"""Generated code preview for one node (brief section 7, inspector tabs)."""

import json
from pathlib import Path

from cloudforge.catalog.loader import Catalog
from cloudforge.generate.preview import failed_nodes, snippets
from cloudforge.main import app
from fastapi.testclient import TestClient

GOLDEN = Path(__file__).parent / "golden"
LOCALS = """locals {
  security_groups = {
    # ir node: alb
    alb = {
      description = "alb"
    }
    # ir node: web
    web = {
      description = "web"
    }
  }

  sg_rules = {
    # ir edge: alb -> web
    "alb.web" = {
      port = 443
    }
    # ir edge: web -> db
    "web.db" = {
      port = 5432
    }
  }

  # ir node: monitoring
  alert_email = "ops@example.com"
}
"""


def test_a_node_gets_its_own_entries_and_its_edges() -> None:
    found = snippets({"infra/envs/prod/locals.tf": LOCALS}, "web")
    assert [s.context for s in found] == ["security_groups", "sg_rules", "sg_rules"]
    assert found[0].text == '# ir node: web\nweb = {\n  description = "web"\n}'
    assert '"web.db" = {' in found[2].text and "alb" not in found[0].text
    assert all(s.file == "infra/envs/prod/locals.tf" for s in found)


def test_a_single_line_entry_is_kept_whole() -> None:
    (found,) = snippets({"x.tf": LOCALS}, "monitoring")
    assert found.text == '# ir node: monitoring\nalert_email = "ops@example.com"'
    assert found.context == "locals"


def test_ids_that_share_a_prefix_are_not_mixed_up() -> None:
    assert snippets({"x.tf": LOCALS}, "we") == []


def test_the_route_renders_generator_output(catalog: Catalog) -> None:
    ir = json.loads((GOLDEN / "three_tier.json").read_text("utf-8"))
    client = TestClient(app)
    response = client.post("/v1/engines/preview?cloud=azure&node=web", json=ir)
    assert response.status_code == 200
    body = response.json()
    assert body["node"] == "web" and body["cloud"] == "azure"
    assert any("ir node: web" in s["text"] for s in body["snippets"])
    assert client.post("/v1/engines/preview?cloud=aws&node=ghost", json=ir).status_code == 404


FILES = {"infra/envs/prod/locals.tf": LOCALS}
IDS = {"alb", "web", "db", "monitoring"}


def test_a_failure_on_a_locals_line_points_at_its_node() -> None:
    line = LOCALS.splitlines().index('      description = "web"') + 1
    output = f"Error: Invalid value\n\n  on locals.tf line {line}, in locals:\n"
    assert failed_nodes(output, FILES, IDS) == ["web"]


def test_keys_and_trace_comments_in_output_are_found() -> None:
    output = 'module.data.aws_db_instance.this["db"]: fails\n# ir edge: alb -> web\n'
    assert failed_nodes(output, FILES, IDS) == ["alb", "db", "web"]


def test_words_that_are_not_node_keys_are_ignored() -> None:
    assert failed_nodes("the web console says db is fine", FILES, IDS) == []
