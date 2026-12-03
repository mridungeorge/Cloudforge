"""Local lab bundle (brief section 15). Covers FR-15."""

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from cloudforge.catalog.loader import Catalog
from cloudforge.generate import lab
from cloudforge.generate.bundle import CLOUDS, build
from cloudforge.ir.models import ArchitectureIR

GOLDEN = Path(__file__).parent / "golden"
DESIGNS = sorted(p.stem for p in GOLDEN.glob("*.json"))


def design(name: str) -> ArchitectureIR:
    return ArchitectureIR.model_validate_json((GOLDEN / f"{name}.json").read_text("utf-8"))


def files(name: str, catalog: Catalog) -> dict[str, str]:
    return lab.generate(design(name), catalog)


def manifests(out: dict[str, str]) -> list[dict[str, Any]]:
    return [d for d in yaml.safe_load_all(out["lab/k8s/lab.yaml"]) if d]


def by_kind(docs: list[dict[str, Any]], kind: str) -> dict[str, dict[str, Any]]:
    return {d["metadata"]["name"]: d for d in docs if d["kind"] == kind}


def env(out: dict[str, str]) -> dict[str, str]:
    pairs = (line.split("=", 1) for line in out["lab/design.env"].splitlines() if "=" in line)
    return {k: v.strip('"') for k, v in pairs}


def stub_deps(workload: dict[str, Any]) -> list[dict[str, Any]]:
    container = workload["spec"]["template"]["spec"]["containers"][0]
    value = next(e["value"] for e in container["env"] if e["name"] == "STUB_DEPS")
    return list(json.loads(value))


@pytest.mark.parametrize("name", DESIGNS)
def test_every_cloud_bundle_has_the_same_lab(catalog: Catalog, name: str) -> None:
    out = files(name, catalog)
    for cloud in CLOUDS:
        bundle = build(cloud, design(name), catalog)
        assert {k: v for k, v in bundle.items() if k.startswith("lab/")} == out


def test_the_output_is_stable(catalog: Catalog) -> None:
    assert files("three_tier", catalog) == files("three_tier", catalog)


@pytest.mark.parametrize("name", DESIGNS)
def test_stand_ins(catalog: Catalog, name: str) -> None:
    ir = design(name)
    docs = manifests(files(name, catalog))
    deployments, sets = by_kind(docs, "Deployment"), by_kind(docs, "StatefulSet")
    for node in ir.nodes:
        name = lab.dns(node.id)
        if node.kind in lab.STUB_KINDS:
            assert name in deployments, node.id
        elif node.kind in ("sql_database", "nosql_database"):
            assert name in sets, node.id
        elif node.kind in ("cache", "queue", "pubsub_topic", "object_storage"):
            assert name in deployments, node.id


def test_replicas_follow_the_design(catalog: Catalog) -> None:
    docs = manifests(files("three_tier", catalog))
    deployments, sets = by_kind(docs, "Deployment"), by_kind(docs, "StatefulSet")
    assert deployments["web"]["spec"]["replicas"] == 2  # min_instances
    assert deployments["alb"]["spec"]["replicas"] == 3  # managed, one per zone
    assert sets["db"]["spec"]["replicas"] == 2  # multi-zone: primary and standby


def test_replicas_are_capped_for_a_laptop(catalog: Catalog) -> None:
    ir = design("three_tier")
    next(n for n in ir.nodes if n.id == "web").props.update(min_instances=40, max_instances=50)
    deployments = by_kind(manifests(lab.generate(ir, catalog)), "Deployment")
    assert deployments["web"]["spec"]["replicas"] == lab.MAX_REPLICAS


def test_workloads_spread_across_zones_and_are_locked_down(catalog: Catalog) -> None:
    docs = manifests(files("container_platform", catalog))
    for workload in [*by_kind(docs, "Deployment").values(), *by_kind(docs, "StatefulSet").values()]:
        pod = workload["spec"]["template"]["spec"]
        spread = pod["topologySpreadConstraints"][0]
        assert spread["topologyKey"] == "topology.kubernetes.io/zone"
        assert pod["automountServiceAccountToken"] is False
        for container in pod["containers"]:
            context = container["securityContext"]
            assert context["allowPrivilegeEscalation"] is False
            assert context["capabilities"] == {"drop": ["ALL"]}
            assert context["readOnlyRootFilesystem"] is True
            assert container["resources"]["limits"]["memory"]
            assert "@" in container["image"] or re.search(r":[\w.-]*\d", container["image"])


def test_kind_has_one_worker_per_zone_and_listens_on_localhost(catalog: Catalog) -> None:
    config = yaml.safe_load(files("container_platform", catalog)["lab/kind.yaml"])
    workers = [n for n in config["nodes"] if n["role"] == "worker"]
    zones = [w["labels"]["topology.kubernetes.io/zone"] for w in workers]
    assert zones == ["zone-a", "zone-b", "zone-c"]
    mappings = config["nodes"][0]["extraPortMappings"]
    assert mappings and all(m["listenAddress"] == "127.0.0.1" for m in mappings)


def test_the_request_path_is_wired_from_the_edges(catalog: Catalog) -> None:
    docs = manifests(files("three_tier", catalog))
    deployments = by_kind(docs, "Deployment")
    services = by_kind(docs, "Service")
    assert services["waf"]["spec"]["type"] == "NodePort"  # the public entry
    assert [d["id"] for d in stub_deps(deployments["waf"])] == ["cdn"]
    web = {d["id"]: d for d in stub_deps(deployments["web"])}
    assert web["db"]["kind"] == "postgres" and web["db"]["hosts"] == ["db-0.db-hl", "db-1.db-hl"]
    assert web["cache"]["kind"] == "cache" and web["assets"]["kind"] == "objects"


def test_queue_consumers_and_topic_fan_out(catalog: Catalog) -> None:
    deployments = by_kind(manifests(files("serverless_api", catalog)), "Deployment")
    worker = deployments["worker"]["spec"]["template"]["spec"]["containers"][0]
    consume = json.loads(next(e["value"] for e in worker["env"] if e["name"] == "STUB_CONSUME"))
    assert consume == [
        {
            "id": "jobs",
            "kind": "queue",
            "url": "redis://jobs:6379/0",
            "password_env": "LAB_PASS_JOBS",
        }
    ]
    names = {e["name"] for e in worker["env"]}
    assert "LAB_PASS_JOBS" in names  # the consumer can authenticate
    platform = by_kind(manifests(files("container_platform", catalog)), "Deployment")
    events = next(d for d in stub_deps(platform["svc"]) if d["id"] == "events")
    assert [q["id"] for q in events["fanout"]] == ["audit_queue"]


def test_network_policy_denies_by_default_and_allows_each_edge(catalog: Catalog) -> None:
    policies = by_kind(manifests(files("three_tier", catalog)), "NetworkPolicy")
    assert policies["default-deny"]["spec"] == {"podSelector": {}, "policyTypes": ["Ingress"]}
    web_to_db = policies["edge-web-db"]["spec"]
    assert web_to_db["podSelector"]["matchLabels"] == {lab.LABEL: "db"}
    assert web_to_db["ingress"][0]["from"][0]["podSelector"]["matchLabels"] == {lab.LABEL: "web"}
    assert "edge-alb-db" not in policies  # no edge, no access
    serverless = by_kind(manifests(files("serverless_api", catalog)), "NetworkPolicy")
    assert "edge-worker-jobs" in serverless  # the consumer connects to the queue
    assert "edge-jobs-worker" not in serverless  # a queue never connects out
    entry = policies["entry-waf"]["spec"]["ingress"][0]
    assert "from" not in entry  # the public entry accepts traffic from outside


def test_no_credential_is_written_into_the_bundle(catalog: Catalog) -> None:
    out = files("three_tier", catalog)
    docs = manifests(out)
    assert not by_kind(docs, "Secret")
    for name, text in out.items():
        assert not re.search(r"(?i)password\s*[:=]\s*['\"]?[A-Za-z0-9]{6,}", text), name
    compose = yaml.safe_load(out["lab/compose.yaml"])
    db = compose["services"]["db"]["environment"]
    assert db["POSTGRES_PASSWORD"].startswith("${LAB_PASS_DB:?")


def test_compose_publishes_only_on_localhost(catalog: Catalog) -> None:
    compose = yaml.safe_load(files("three_tier", catalog)["lab/compose.yaml"])
    services = compose["services"]
    published = [p for s in services.values() if "profiles" not in s for p in s.get("ports", [])]
    assert published == ["127.0.0.1:8080:8080"]
    assert services["grafana"]["ports"] == ["127.0.0.1:3000:3000"]  # observability profile
    assert set(compose["services"]["web"]["networks"]) == {"app", "data", "services"}


def test_design_settings_for_the_scripts(catalog: Catalog) -> None:
    values = env(files("serverless_api", catalog))
    assert values["LAB_ZONES"] == "zone-a zone-b"
    assert values["LAB_ENTRY_PORTS"] == "8080"
    assert set(values["LAB_STUBS"].split()) == {"api", "handler", "worker"}
    assert values["LAB_DATABASES"] == "orders"
    assert values["LAB_RTO_SECONDS"] == "300"  # no RTO set: the five-minute drill limit


def test_load_test_is_sized_from_the_peak(catalog: Catalog) -> None:
    ir = design("three_tier")
    ir.requirements.requests_per_second_peak = 120
    assert "rate: 120," in lab.generate(ir, catalog)["lab/load.js"]


def test_the_readme_says_what_is_not_emulated(catalog: Catalog) -> None:
    readme = files("container_platform", catalog)["lab/README.md"]
    assert "MySQL" in readme and "PostgreSQL" in readme
    assert "not proof" in readme
    assert "8 GB" in readme


def test_designs_without_runnable_parts_have_no_lab(catalog: Catalog) -> None:
    ir = design("three_tier")
    ir.nodes = [n for n in ir.nodes if n.kind in ("network", "subnet_tier", "dns_zone")]
    ir.edges = []
    assert lab.generate(ir, catalog) == {}
