"""Local lab bundle (brief section 15): Docker Compose and Kubernetes on kind, from the IR.

The lab proves wiring and failure behaviour, not cloud SLAs, IAM or cost. It is the same for
every cloud lens. Credentials are not part of the bundle: lab.sh makes random ones on the user's
machine.
"""

import json
import re
from collections.abc import Iterable
from typing import Any

import yaml

from cloudforge.catalog.loader import Catalog
from cloudforge.generate.common import GenerationError
from cloudforge.ir.models import INTERNET, ArchitectureIR, Node

STUB_KINDS = frozenset(
    {
        "vm_group",
        "vm_single",
        "container_service",
        "kubernetes",
        "function",
        "load_balancer_http",
        "api_gateway",
        "cdn",
        "waf",
        "static_site",
    }
)
_MANAGED = frozenset({"function", "load_balancer_http", "api_gateway", "cdn", "waf", "static_site"})
_DATABASES = frozenset({"sql_database", "nosql_database"})
_BROKERS = frozenset({"cache", "queue", "pubsub_topic"})
_SECRETS = frozenset({"secrets", "kms_key"})
_RUNNING = STUB_KINDS | _DATABASES | _BROKERS | {"object_storage"}

LABEL = "cloudforge.dev/node"
NAMESPACE = "cloudforge-lab"
CLUSTER = "cloudforge-lab"
MAX_REPLICAS = 6
DRILL_LIMIT_SECONDS = 300
ENTRY_PORT = 8080
NODE_PORT = 30080

KIND_NODE = "kindest/node:v1.35.0"
POSTGRES = "postgres:17.7-alpine"
VALKEY = "valkey/valkey:8.1.4-alpine"
PROMETHEUS = "prom/prometheus:v3.8.0"
GRAFANA = "grafana/grafana:12.3.0"
K6 = "grafana/k6:1.4.2"
ZONE_KEY = "topology.kubernetes.io/zone"


class _Dumper(yaml.SafeDumper):
    """Indents lists under their key, as yamllint expects."""

    def increase_indent(self, flow: bool = False, indentless: bool = False) -> None:
        super().increase_indent(flow, False)


def _yaml(*documents: Any) -> str:
    return yaml.dump_all(documents, Dumper=_Dumper, sort_keys=False, explicit_start=True, width=100)


def _plain(document: Any, sort_keys: bool = False) -> str:
    return yaml.dump(document, Dumper=_Dumper, sort_keys=sort_keys, width=100)


def dns(node_id: str) -> str:
    """A node id as a Kubernetes and Compose name: no underscores, no trailing dash."""
    return re.sub(r"[-_]+$", "", node_id.replace("_", "-")) or "x"


def credential(node_id: str) -> str:
    return "LAB_PASS_" + re.sub(r"[^A-Z0-9]", "_", node_id.upper())


class _Lab:
    def __init__(self, ir: ArchitectureIR, catalog: Catalog) -> None:
        self.ir = ir
        self.catalog = catalog
        self.nodes = {n.id: n for n in ir.nodes}
        self.running = [n for n in ir.nodes if n.kind in _RUNNING]
        self.zones = [f"zone-{chr(ord('a') + i)}" for i in range(ir.placement.zones)]
        self.stubs = [n for n in self.running if n.kind in STUB_KINDS]
        self.databases = [n for n in self.running if n.kind in _DATABASES]
        names = [dns(n.id) for n in self.running]
        if len(names) != len(set(names)):
            raise GenerationError("two components have the same lab name; rename one")
        self.credentials = sorted(
            {credential(n.id) for n in ir.nodes if n.kind in _DATABASES | _BROKERS | _SECRETS}
        )
        self.entries = self._entries()

    # -- the graph

    def props(self, node: Node) -> dict[str, Any]:
        return self.catalog.resolve_props(node.kind, node.props)

    def out(self, node_id: str) -> list[Node]:
        return [self.nodes[e.to] for e in self.ir.edges if e.from_ == node_id]

    def into(self, node_id: str) -> list[Node]:
        return [
            self.nodes[e.from_] for e in self.ir.edges if e.to == node_id and e.from_ in self.nodes
        ]

    def _entries(self) -> list[Node]:
        """Running components the internet reaches first, looking past ones without a stand-in."""
        found: list[Node] = []
        seen: set[str] = set()
        todo = [e.to for e in self.ir.edges if e.from_ == INTERNET]
        while todo:
            node = self.nodes[todo.pop(0)]
            if node.id in seen:
                continue
            seen.add(node.id)
            if node.kind in STUB_KINDS:
                found.append(node)
            else:
                todo += [n.id for n in self.out(node.id)]
        return found

    def replicas(self, node: Node) -> int:
        p = self.props(node)
        if node.kind in ("vm_group", "container_service"):
            count = p["min_instances"]
        elif node.kind == "kubernetes":
            count = p["min_nodes"]
        elif node.kind in _MANAGED:
            count = len(self.zones)
        elif node.kind == "sql_database":
            count = 2 if p["multi_zone"] and len(self.zones) > 1 else 1
        elif node.kind == "nosql_database":
            count = 2 if len(self.zones) > 1 else 1  # the managed services span zones
        else:
            count = 1
        return max(1, min(int(count), MAX_REPLICAS))

    def db_hosts(self, node: Node, compose: bool) -> list[str]:
        name = dns(node.id)
        if compose:
            return [name]
        return [f"{name}-{i}.{name}-hl" for i in range(self.replicas(node))]

    def dependency(self, target: Node, compose: bool) -> dict[str, Any] | None:
        name = dns(target.id)
        if target.kind in STUB_KINDS:
            return {"id": target.id, "kind": "http", "url": f"http://{name}:8080"}
        if target.kind in _DATABASES:
            return {
                "id": target.id,
                "kind": "postgres" if target.kind == "sql_database" else "document",
                "hosts": self.db_hosts(target, compose),
                "password_env": credential(target.id),
            }
        if target.kind in _BROKERS:
            kind = {"cache": "cache", "queue": "queue", "pubsub_topic": "topic"}[target.kind]
            dep: dict[str, Any] = {
                "id": target.id,
                "kind": kind,
                "url": f"redis://{name}:6379/0",
                "password_env": credential(target.id),
            }
            if kind == "topic":
                dep["fanout"] = [
                    {
                        "id": q.id,
                        "kind": "queue",
                        "url": f"redis://{dns(q.id)}:6379/0",
                        "password_env": credential(q.id),
                    }
                    for q in self.out(target.id)
                    if q.kind == "queue"
                ]
            return dep
        if target.kind == "object_storage":
            return {"id": target.id, "kind": "objects", "url": f"http://{name}:8080"}
        if target.kind in _SECRETS:
            return {"id": target.id, "kind": "secret", "password_env": credential(target.id)}
        return None

    def deps(self, node: Node, compose: bool) -> list[dict[str, Any]]:
        found = (self.dependency(t, compose) for t in self.out(node.id))
        return [d for d in found if d is not None]

    def consumes(self, node: Node) -> list[dict[str, Any]]:
        return [
            {
                "id": source.id,
                "kind": "queue" if source.kind == "queue" else "topic",
                "url": f"redis://{dns(source.id)}:6379/0",
                "password_env": credential(source.id),
            }
            for source in self.into(node.id)
            if source.kind in ("queue", "pubsub_topic")
        ]

    def passwords(self, node: Node) -> list[str]:
        """Credentials a stub needs: its dependencies' and the queues it reads."""
        keys = [d["password_env"] for d in self.deps(node, False) if "password_env" in d]
        for dep in self.deps(node, False):
            keys += [q["password_env"] for q in dep.get("fanout", [])]
        keys += [s["password_env"] for s in self.consumes(node)]
        return sorted(set(keys))

    def clients(self, target: Node) -> list[Node]:
        """Running components that open connections to the target."""
        # Only stubs open connections; a queue edge into a worker means the worker reads it.
        found = [s for s in self.into(target.id) if s.kind in STUB_KINDS]
        if target.kind in ("queue", "pubsub_topic"):
            found += [c for c in self.out(target.id) if c.kind in STUB_KINDS]  # consumers
        if target.kind == "queue":  # publishers that fan out to it
            for topic in self.into(target.id):
                if topic.kind == "pubsub_topic":
                    found += [s for s in self.into(topic.id) if s.kind in STUB_KINDS]
        unique: dict[str, Node] = {n.id: n for n in found if n.id != target.id}
        return list(unique.values())


# -- Kubernetes --------------------------------------------------------------------------------


def _locked(user: int, read_only: bool = True) -> dict[str, Any]:
    return {
        "runAsNonRoot": True,
        "runAsUser": user,
        "allowPrivilegeEscalation": False,
        "readOnlyRootFilesystem": read_only,
        "capabilities": {"drop": ["ALL"]},
        "seccompProfile": {"type": "RuntimeDefault"},
    }


def _secret_env(key: str, name: str | None = None) -> dict[str, Any]:
    ref = {"secretKeyRef": {"name": "lab-credentials", "key": key}}
    return {"name": name or key, "valueFrom": ref}


def _pod(node: Node, containers: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    labels = {LABEL: dns(node.id)}
    return {
        "metadata": {"labels": labels},
        "spec": {
            "automountServiceAccountToken": False,
            "topologySpreadConstraints": [
                {
                    "maxSkew": 1,
                    "topologyKey": ZONE_KEY,
                    "whenUnsatisfiable": "DoNotSchedule",
                    "nodeTaintsPolicy": "Honor",
                    "labelSelector": {"matchLabels": labels},
                }
            ],
            "containers": containers,
            **extra,
        },
    }


def _metadata(name: str) -> dict[str, Any]:
    return {"name": name, "namespace": NAMESPACE}


def _deployment(
    node: Node, replicas: int, container: dict[str, Any], **extra: Any
) -> dict[str, Any]:
    name = dns(node.id)
    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": _metadata(name) | {"labels": {LABEL: name}},
        "spec": {
            "replicas": replicas,
            "selector": {"matchLabels": {LABEL: name}},
            "template": _pod(node, [container], **extra),
        },
    }


def _service(name: str, selector: str, port: int, **spec: Any) -> dict[str, Any]:
    return {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": _metadata(name),
        "spec": {
            "selector": {LABEL: selector},
            "ports": [{"name": "main", "port": port, "targetPort": port, **spec.pop("node", {})}],
            **spec,
        },
    }


def _empty(*names: str) -> list[dict[str, Any]]:
    return [{"name": n, "emptyDir": {}} for n in names]


def _stub_container(lab: _Lab, node: Node, image: str, role: str = "") -> dict[str, Any]:
    env: list[dict[str, Any]] = [{"name": "STUB_NAME", "value": node.id}]
    if role:
        env.append({"name": "STUB_ROLE", "value": role})
    else:
        env.append({"name": "STUB_DEPS", "value": json.dumps(lab.deps(node, False))})
        if consume := lab.consumes(node):
            env.append({"name": "STUB_CONSUME", "value": json.dumps(consume)})
        env += [_secret_env(key) for key in lab.passwords(node)]
    health = {"httpGet": {"path": "/health", "port": 8080}, "periodSeconds": 3}
    return {
        "name": "stub",
        "image": image,
        "imagePullPolicy": "IfNotPresent",
        "ports": [{"containerPort": 8080}],
        "env": env,
        "readinessProbe": health,
        "livenessProbe": health | {"failureThreshold": 5},
        "resources": {"requests": {"cpu": "10m", "memory": "32Mi"}, "limits": {"memory": "128Mi"}},
        "securityContext": _locked(10001),
    }


def _database(lab: _Lab, node: Node) -> list[dict[str, Any]]:
    name = dns(node.id)
    replicas = lab.replicas(node)
    container = {
        "name": "postgres",
        "image": POSTGRES,
        "imagePullPolicy": "IfNotPresent",
        "command": ["sh", "/scripts/postgres-start.sh"],
        "env": [
            _secret_env(credential(node.id), "POSTGRES_PASSWORD"),
            {"name": "PEERS", "value": " ".join(lab.db_hosts(node, False))},
        ],
        "ports": [{"containerPort": 5432}],
        "readinessProbe": {
            "exec": {"command": ["pg_isready", "-q", "-h", "127.0.0.1"]},
            "periodSeconds": 3,
        },
        "resources": {"requests": {"cpu": "20m", "memory": "64Mi"}, "limits": {"memory": "256Mi"}},
        "securityContext": _locked(70),
        "volumeMounts": [
            {"name": "data", "mountPath": "/var/lib/postgresql/data"},
            {"name": "run", "mountPath": "/var/run/postgresql"},
            {"name": "tmp", "mountPath": "/tmp"},
            {"name": "scripts", "mountPath": "/scripts"},
        ],
    }
    volumes = [
        *_empty("data", "run", "tmp"),
        {"name": "scripts", "configMap": {"name": "postgres-start"}},
    ]
    pod = _pod(
        node,
        [container],
        securityContext={"fsGroup": 70},
        terminationGracePeriodSeconds=5,
        volumes=volumes,
    )
    statefulset = {
        "apiVersion": "apps/v1",
        "kind": "StatefulSet",
        "metadata": _metadata(name) | {"labels": {LABEL: name}},
        "spec": {
            "serviceName": f"{name}-hl",
            "replicas": replicas,
            "podManagementPolicy": "Parallel",
            "selector": {"matchLabels": {LABEL: name}},
            "template": pod,
        },
    }
    headless = _service(f"{name}-hl", name, 5432, clusterIP="None", publishNotReadyAddresses=True)
    return [statefulset, headless]


def _broker(node: Node) -> list[dict[str, Any]]:
    name = dns(node.id)
    container = {
        "name": "valkey",
        "image": VALKEY,
        "imagePullPolicy": "IfNotPresent",
        "command": [
            "sh",
            "-c",
            'exec valkey-server --requirepass "$LAB_PASS" --save "" --appendonly no --dir /data',
        ],
        "env": [_secret_env(credential(node.id), "LAB_PASS")],
        "ports": [{"containerPort": 6379}],
        "readinessProbe": {"tcpSocket": {"port": 6379}, "periodSeconds": 3},
        "resources": {"requests": {"cpu": "10m", "memory": "16Mi"}, "limits": {"memory": "96Mi"}},
        "securityContext": _locked(999),
        "volumeMounts": [{"name": "data", "mountPath": "/data"}],
    }
    return [
        _deployment(node, 1, container, volumes=_empty("data")),
        _service(name, name, 6379),
    ]


def _policy(name: str, target: str, port: int, sources: Iterable[str] | None) -> dict[str, Any]:
    rule: dict[str, Any] = {"ports": [{"protocol": "TCP", "port": port}]}
    if sources is not None:
        rule["from"] = [{"podSelector": {"matchLabels": {LABEL: s}}} for s in sources]
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": _metadata(name),
        "spec": {
            "podSelector": {"matchLabels": {LABEL: target}},
            "policyTypes": ["Ingress"],
            "ingress": [rule],
        },
    }


def _port(node: Node) -> int:
    if node.kind in _DATABASES:
        return 5432
    if node.kind in _BROKERS:
        return 6379
    return 8080


def _policies(lab: _Lab) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = [
        {
            "apiVersion": "networking.k8s.io/v1",
            "kind": "NetworkPolicy",
            "metadata": _metadata("default-deny"),
            "spec": {"podSelector": {}, "policyTypes": ["Ingress"]},
        }
    ]
    for node in lab.entries:
        docs.append(_policy(f"entry-{dns(node.id)}", dns(node.id), 8080, None))
    for target in lab.running:
        for source in lab.clients(target):
            name = f"edge-{dns(source.id)}-{dns(target.id)}"
            docs.append(_policy(name, dns(target.id), _port(target), [dns(source.id)]))
    for db in lab.databases:
        if lab.replicas(db) > 1:  # replication and failover checks between the copies
            name = dns(db.id)
            docs.append(_policy(f"peers-{name}", name, 5432, [name]))
    return docs


def kubernetes(lab: _Lab, stub_image: str) -> str:
    docs: list[dict[str, Any]] = []
    if lab.databases:
        script = (lab.catalog.root / "lab" / "postgres-start.sh").read_text("utf-8")
        docs.append(
            {
                "apiVersion": "v1",
                "kind": "ConfigMap",
                "metadata": _metadata("postgres-start"),
                "data": {"postgres-start.sh": script},
            }
        )
    for node in lab.running:
        name = dns(node.id)
        if node.kind in STUB_KINDS:
            container = _stub_container(lab, node, stub_image)
            docs.append(_deployment(node, lab.replicas(node), container))
            if node in lab.entries:
                index = lab.entries.index(node)
                node_port = {"nodePort": NODE_PORT + index}
                docs.append(_service(name, name, 8080, type="NodePort", node=node_port))
            else:
                docs.append(_service(name, name, 8080))
        elif node.kind in _DATABASES:
            docs += _database(lab, node)
        elif node.kind in _BROKERS:
            docs += _broker(node)
        elif node.kind == "object_storage":
            container = _stub_container(lab, node, stub_image, role="objects")
            docs += [_deployment(node, 1, container), _service(name, name, 8080)]
    docs += _policies(lab)
    return _yaml(*docs)


def _namespace() -> str:
    labels = {f"pod-security.kubernetes.io/{m}": "restricted" for m in ("enforce", "warn")}
    return _yaml(
        {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": NAMESPACE, "labels": labels}}
    )


def kind_config(lab: _Lab) -> str:
    mappings = [
        {
            "containerPort": NODE_PORT + i,
            "hostPort": ENTRY_PORT + i,
            "listenAddress": "127.0.0.1",
            "protocol": "TCP",
        }
        for i in range(len(lab.entries))
    ]
    nodes: list[dict[str, Any]] = [
        {"role": "control-plane", "image": KIND_NODE, "extraPortMappings": mappings}
    ]
    nodes += [
        {"role": "worker", "image": KIND_NODE, "labels": {ZONE_KEY: zone}} for zone in lab.zones
    ]
    return _yaml({"kind": "Cluster", "apiVersion": "kind.x-k8s.io/v1alpha4", "nodes": nodes})


# -- Observability -----------------------------------------------------------------------------

_DASHBOARD = {
    "title": "CloudForge lab: request path",
    "uid": "cloudforge-lab",
    "schemaVersion": 39,
    "time": {"from": "now-15m", "to": "now"},
    "refresh": "5s",
    "panels": [
        {
            "type": "timeseries",
            "title": title,
            "gridPos": {"h": 8, "w": 12, "x": 12 * (i % 2), "y": 8 * (i // 2)},
            "datasource": {"type": "prometheus", "uid": "prometheus"},
            "targets": [{"expr": expr, "legendFormat": "{{name}}"}],
        }
        for i, (title, expr) in enumerate(
            [
                ("Requests a second", "rate(lab_stub_requests_total[1m])"),
                ("Failed probes a second", "rate(lab_stub_probe_failures_total[1m])"),
                (
                    "Mean latency (seconds)",
                    "rate(lab_stub_request_seconds_sum[1m]) / rate(lab_stub_requests_total[1m])",
                ),
                ("Messages consumed a second", "rate(lab_stub_messages_consumed_total[1m])"),
            ]
        )
    ],
}
_DATASOURCE = {
    "apiVersion": 1,
    "datasources": [
        {
            "name": "Prometheus",
            "uid": "prometheus",
            "type": "prometheus",
            "url": "http://prometheus:9090",
            "isDefault": True,
        }  # fmt: skip
    ],
}
_PROVIDER = {
    "apiVersion": 1,
    "providers": [{"name": "lab", "type": "file", "options": {"path": "/etc/grafana/dashboards"}}],
}


def _prometheus_config(targets: list[str] | None) -> str:
    if targets is None:  # Kubernetes: every stub pod in the namespace
        job: dict[str, Any] = {
            "job_name": "lab",
            "kubernetes_sd_configs": [{"role": "pod", "namespaces": {"names": [NAMESPACE]}}],
            "relabel_configs": [
                {
                    "source_labels": ["__meta_kubernetes_pod_container_port_number"],
                    "regex": "8080",
                    "action": "keep",
                },  # fmt: skip
            ],
        }
    else:
        job = {"job_name": "lab", "static_configs": [{"targets": targets}]}
    return _plain({"global": {"scrape_interval": "5s"}, "scrape_configs": [job]}, sort_keys=False)


def observability(lab: _Lab) -> str:
    def workload(name: str, image: str, user: int, port: int, **pod: Any) -> list[dict[str, Any]]:
        node = Node(id=name, kind="observability", name=name)
        container = {
            "name": name,
            "image": image,
            "imagePullPolicy": "IfNotPresent",
            "ports": [{"containerPort": port}],
            "resources": {
                "requests": {"cpu": "20m", "memory": "64Mi"},
                "limits": {"memory": "256Mi"},
            },
            "securityContext": _locked(user),
            **pod.pop("container"),
        }
        deployment = _deployment(node, 1, container, **pod)
        return [deployment, _service(name, name, port)]

    prometheus = workload(
        "prometheus",
        PROMETHEUS,
        65534,
        9090,
        serviceAccountName="prometheus",
        volumes=[{"name": "config", "configMap": {"name": "prometheus"}}, *_empty("data")],
        container={
            "args": [
                "--config.file=/etc/prometheus/prometheus.yml",
                "--storage.tsdb.path=/data",
                "--storage.tsdb.retention.time=1d",
            ],  # fmt: skip
            "volumeMounts": [
                {"name": "config", "mountPath": "/etc/prometheus"},
                {"name": "data", "mountPath": "/data"},
            ],
        },
    )
    prometheus[0]["spec"]["template"]["spec"]["automountServiceAccountToken"] = True
    grafana = workload(
        "grafana",
        GRAFANA,
        472,
        3000,
        volumes=[
            {
                "name": "provisioning",
                "configMap": {
                    "name": "grafana",
                    "items": [
                        {"key": "datasource.yaml", "path": "datasources/datasource.yaml"},
                        {"key": "dashboards.yaml", "path": "dashboards/dashboards.yaml"},
                    ],
                },
            },
            {
                "name": "dashboards",
                "configMap": {
                    "name": "grafana",
                    "items": [{"key": "lab.json", "path": "lab.json"}],
                },
            },
            *_empty("data", "tmp"),
        ],
        container={
            "env": [
                {"name": "GF_AUTH_ANONYMOUS_ENABLED", "value": "true"},
                {"name": "GF_AUTH_ANONYMOUS_ORG_ROLE", "value": "Viewer"},
                {"name": "GF_AUTH_DISABLE_LOGIN_FORM", "value": "true"},
                {"name": "GF_ANALYTICS_REPORTING_ENABLED", "value": "false"},
                {"name": "GF_ANALYTICS_CHECK_FOR_UPDATES", "value": "false"},
                {"name": "GF_PATHS_DATA", "value": "/var/lib/grafana"},
                {"name": "GF_PLUGINS_PREINSTALL_DISABLED", "value": "true"},
            ],
            "volumeMounts": [
                {"name": "provisioning", "mountPath": "/etc/grafana/provisioning"},
                {"name": "dashboards", "mountPath": "/etc/grafana/dashboards"},
                {"name": "data", "mountPath": "/var/lib/grafana"},
                {"name": "tmp", "mountPath": "/tmp"},
            ],
        },
    )
    rbac = [
        {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": _metadata("prometheus")},
        {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "Role",
            "metadata": _metadata("prometheus"),
            "rules": [
                {"apiGroups": [""], "resources": ["pods"], "verbs": ["get", "list", "watch"]}
            ],
        },
        {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "RoleBinding",
            "metadata": _metadata("prometheus"),
            "roleRef": {
                "apiGroup": "rbac.authorization.k8s.io",
                "kind": "Role",
                "name": "prometheus",
            },
            "subjects": [{"kind": "ServiceAccount", "name": "prometheus", "namespace": NAMESPACE}],
        },
    ]
    configs = [
        {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": _metadata("prometheus"),
            "data": {"prometheus.yml": _prometheus_config(None)},
        },
        {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": _metadata("grafana"),
            "data": {
                "datasource.yaml": _plain(_DATASOURCE, sort_keys=False),
                "dashboards.yaml": _plain(_PROVIDER, sort_keys=False),
                "lab.json": json.dumps(_DASHBOARD, indent=2),
            },
        },
    ]
    stubs = [dns(n.id) for n in lab.running if n.kind in STUB_KINDS | {"object_storage"}]
    scrape = {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": _metadata("prometheus-scrape"),
        "spec": {
            "podSelector": {
                "matchExpressions": [{"key": LABEL, "operator": "In", "values": stubs}]
            },
            "policyTypes": ["Ingress"],
            "ingress": [
                {
                    "from": [{"podSelector": {"matchLabels": {LABEL: "prometheus"}}}],
                    "ports": [{"protocol": "TCP", "port": 8080}],
                }
            ],  # fmt: skip
        },
    }
    query = _policy("grafana-prometheus", "prometheus", 9090, ["grafana"])
    return _yaml(*rbac, *configs, *prometheus, *grafana, scrape, query)


# -- Docker Compose ----------------------------------------------------------------------------


def _network(lab: _Lab, node: Node) -> str:
    return dns(node.parent) if node.parent else "services"


def compose(lab: _Lab, stub_image: str) -> str:
    services: dict[str, Any] = {}
    networks: set[str] = set()
    hardened = {"read_only": True, "cap_drop": ["ALL"], "security_opt": ["no-new-privileges:true"]}
    for node in lab.running:
        name = dns(node.id)
        joined = {_network(lab, node)}
        joined |= {_network(lab, t) for t in lab.out(node.id) if t.kind in _RUNNING}
        if node.kind in STUB_KINDS:
            joined |= {_network(lab, s) for s in lab.into(node.id) if s.kind in _BROKERS}
            for dep in lab.deps(node, True):
                for queue in dep.get("fanout", []):
                    joined.add(_network(lab, lab.nodes[queue["id"]]))
        networks |= joined
        required = "{key}:?run ./lab.sh up first"
        if node.kind in STUB_KINDS or node.kind == "object_storage":
            env: dict[str, str] = {"STUB_NAME": node.id}
            if node.kind == "object_storage":
                env["STUB_ROLE"] = "objects"
            else:
                env["STUB_DEPS"] = json.dumps(lab.deps(node, True))
                if consume := lab.consumes(node):
                    env["STUB_CONSUME"] = json.dumps(consume)
                for key in lab.passwords(node):
                    env[key] = "${" + required.format(key=key) + "}"
            service: dict[str, Any] = {
                "image": stub_image,
                "build": {"context": "stub"},
                "user": "10001",
                "environment": env,
                "healthcheck": {
                    "test": [
                        "CMD",
                        "python",
                        "-c",
                        "import urllib.request as u; "
                        "u.urlopen('http://127.0.0.1:8080/health', timeout=2)",
                    ],
                    "interval": "3s",
                    "retries": 20,
                },  # fmt: skip
                "mem_limit": "128m",
            }
            if node in lab.entries:
                port = ENTRY_PORT + lab.entries.index(node)
                service["ports"] = [f"127.0.0.1:{port}:8080"]
        elif node.kind in _DATABASES:
            key = credential(node.id)
            service = {
                "image": POSTGRES,
                "environment": {"POSTGRES_PASSWORD": "${" + required.format(key=key) + "}"},
                "tmpfs": ["/var/lib/postgresql/data", "/var/run/postgresql", "/tmp"],
                "healthcheck": {
                    "test": ["CMD", "pg_isready", "-q", "-h", "127.0.0.1"],
                    "interval": "3s",
                    "retries": 20,
                },
                "mem_limit": "256m",
            }
        else:
            key = credential(node.id)
            service = {
                "image": VALKEY,
                "command": [
                    "sh",
                    "-c",
                    'exec valkey-server --requirepass "$$LAB_PASS" --save "" --appendonly no',
                ],
                "environment": {"LAB_PASS": "${" + required.format(key=key) + "}"},
                "user": "999",
                "tmpfs": ["/data"],
                # Without the password ping answers NOAUTH, which still proves it is up.
                "healthcheck": {
                    "test": ["CMD-SHELL", "valkey-cli ping | grep -qE 'PONG|NOAUTH'"],
                    "interval": "3s",
                    "retries": 20,
                },
                "mem_limit": "96m",
            }
        service |= hardened
        if node.kind in _DATABASES:
            service.pop("read_only")
            service["cap_add"] = ["CHOWN", "SETUID", "SETGID", "DAC_OVERRIDE", "FOWNER"]
        service["networks"] = sorted(joined)
        services[name] = service
    services["prometheus"] = {
        "image": PROMETHEUS,
        "profiles": ["observability"],
        "volumes": ["./observability/prometheus-compose.yml:/etc/prometheus/prometheus.yml:ro"],
        "networks": sorted(networks),
        "mem_limit": "256m",
    }
    services["grafana"] = {
        "image": GRAFANA,
        "profiles": ["observability"],
        "ports": ["127.0.0.1:3000:3000"],
        "environment": {
            "GF_AUTH_ANONYMOUS_ENABLED": "true",
            "GF_AUTH_ANONYMOUS_ORG_ROLE": "Viewer",
            "GF_AUTH_DISABLE_LOGIN_FORM": "true",
            "GF_ANALYTICS_REPORTING_ENABLED": "false",
            "GF_ANALYTICS_CHECK_FOR_UPDATES": "false",
            "GF_PLUGINS_PREINSTALL_DISABLED": "true",
        },
        "volumes": [
            "./observability/datasource.yaml:/etc/grafana/provisioning/datasources/lab.yaml:ro",
            "./observability/dashboards.yaml:/etc/grafana/provisioning/dashboards/lab.yaml:ro",
            "./observability/lab.json:/etc/grafana/dashboards/lab.json:ro",
        ],
        "networks": sorted(networks),
        "mem_limit": "256m",
    }
    document = {
        "name": CLUSTER,
        "services": services,
        "networks": {n: {} for n in sorted(networks)},
    }
    return _yaml(document)


# -- Scripts and docs --------------------------------------------------------------------------


def _limits(lab: _Lab) -> tuple[int, int]:
    """Seconds a drill may take to recover (the RTO, at most five minutes), and the RPO."""
    r = lab.ir.requirements
    rto = min(r.rto_minutes * 60, DRILL_LIMIT_SECONDS) if r.rto_minutes else DRILL_LIMIT_SECONDS
    return rto, r.rpo_minutes * 60 if r.rpo_minutes is not None else 900


def _design_env(lab: _Lab, stub_image: str) -> str:
    r = lab.ir.requirements
    rto, rpo = _limits(lab)
    values = {
        "LAB_NAME": CLUSTER,
        "LAB_NS": NAMESPACE,
        "LAB_ZONES": " ".join(lab.zones),
        "LAB_ENTRY_PORTS": " ".join(str(ENTRY_PORT + i) for i in range(len(lab.entries))),
        "LAB_NODE_PORT": str(NODE_PORT),
        "LAB_STUBS": " ".join(dns(n.id) for n in lab.stubs),
        "LAB_DATABASES": " ".join(dns(n.id) for n in lab.databases),
        "LAB_CREDENTIALS": " ".join(lab.credentials),
        "LAB_RTO_SECONDS": str(rto),
        "LAB_RPO_SECONDS": str(rpo),
        "LAB_PEAK_RPS": str(r.requests_per_second_peak or 20),
        "LAB_STUB_IMAGE": stub_image,
        "LAB_IMAGES": " ".join(
            [
                *([POSTGRES] if lab.databases else []),
                *([VALKEY] if any(n.kind in _BROKERS for n in lab.running) else []),
            ]
        ),  # fmt: skip
        "LAB_K6_IMAGE": K6,
    }
    lines = ["# Settings for lab.sh, generated from the design. Contains no credentials."]
    lines += [f'{key}="{value}"' for key, value in values.items()]
    return "\n".join(lines) + "\n"


def _load_script(lab: _Lab) -> str:
    rate = lab.ir.requirements.requests_per_second_peak or 20
    return f"""// k6 load at the design's peak request rate.
// The thresholds are lab checks, not SLOs.
import http from "k6/http";
import {{ check }} from "k6";

export const options = {{
  scenarios: {{
    peak: {{
      executor: "constant-arrival-rate",
      rate: {rate},
      timeUnit: "1s",
      duration: "60s",
      preAllocatedVUs: {max(10, rate // 5)},
      maxVUs: {max(50, rate * 2)},
    }},
  }},
  thresholds: {{
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<500"],
  }},
}};

export default function () {{
  const response = http.get(`${{__ENV.TARGET}}/`);
  check(response, {{ "status is 200": (r) => r.status === 200 }});
}}

// One line lab.sh records as evidence: p95 latency, error rate and whether the thresholds held.
export function handleSummary(data) {{
  const p95 = Math.round(data.metrics.http_req_duration.values["p(95)"]);
  const errors = Math.round(data.metrics.http_req_failed.values.rate * 100);
  const held = Object.values(data.metrics).every(
    (m) => !m.thresholds || Object.values(m.thresholds).every((t) => t.ok),
  );
  const result = held ? "PASSED" : "FAILED";
  return {{
    stdout:
      `p95 ${{p95}} ms, ${{errors}}% errors: ${{result}}\n` +
      `cloudforge-load p95_ms=${{p95}} error_pct=${{errors}} result=${{result}}\n`,
  }};
}}
"""


_STAND_INS = {
    "Compute and edge services": "the CloudForge stub, built on your machine from `stub/`",
    "SQL and NoSQL databases": "PostgreSQL; two copies with automatic failover when multi-zone",
    "Caches, queues and topics": "Valkey (Redis-compatible), one per component",
    "Object storage": "the stub's in-memory object store (create bucket, put, get; no signing)",
    "Secrets and keys": "a Kubernetes Secret or Compose variable, random per lab",
    "Networks, subnets and firewall rules": "Compose networks; Kubernetes NetworkPolicy per edge",
    "Observability": "Prometheus and Grafana with a request-path dashboard",
}

# Parts by title that the lab covers another way, so the readme does not list them as left out.
_NOT_RUNNABLE = {
    "Network",
    "Subnet group",
    "Firewall rules",
    "Monitoring and logs",
    "Secret store",
    "Encryption key",
}


def _readme(lab: _Lab) -> str:
    mysql = [n.name for n in lab.databases if lab.props(n).get("engine") == "mysql"]
    rows = "\n".join(f"| {k} | {v} |" for k, v in _STAND_INS.items())
    rate = lab.ir.requirements.requests_per_second_peak or 20
    skipped = sorted(
        {lab.catalog.kinds[n.kind].title for n in lab.ir.nodes}
        - {lab.catalog.kinds[n.kind].title for n in lab.running}
        - {
            "Network",
            "Subnet group",
            "Firewall rules",
            "Monitoring and logs",
            "Secret store",
            "Encryption key",
        }
    )
    notes = []
    if mysql:
        notes.append(
            f"- {', '.join(mysql)} uses MySQL in the design; the lab runs PostgreSQL in its place."
        )
    notes.append(
        "- Caches run as one copy even when the design is multi-zone: draining their zone causes a"
        " short outage that a managed multi-zone cache would not."
    )
    notes.append(f"- Replica counts follow the design, up to {MAX_REPLICAS} per component.")
    notes.append(
        "- Topics deliver to their queues through the publisher, not a broker-side subscription."
    )
    if skipped:
        notes.append(f"- Not run in the lab: {', '.join(skipped)}.")
    return f"""# Local lab: {lab.ir.project.name}

This runs the design's topology on your machine so you can send traffic through it and break
things. It shows wiring and failure behaviour. It is not proof that the cloud services work, and
it says nothing about cloud SLAs, IAM or cost. Nothing here talks to a cloud account.

## Needs

- Docker, with 8 GB of memory for the default profile; `LAB_PROFILE=small` leaves out
  Prometheus and Grafana and needs about 4 GB.
- For Kubernetes: [kind](https://kind.sigs.k8s.io/) and kubectl. On Windows use Git Bash.

## Run it

```bash
make lab-up                  # Kubernetes on kind, then probes every component
make lab-probe
./lab.sh drill drain-zone {lab.zones[0]}
make lab-down
./lab.sh up compose          # the quick look: one copy of each, no zones
```

The request path answers on http://127.0.0.1:{ENTRY_PORT}/probe. Ports listen on localhost only.

## Drills

| Command | What it does |
|---|---|
| `./lab.sh drill drain-zone ZONE` | Drains every node in a zone ({", ".join(lab.zones)}) |
| `./lab.sh drill kill-instance ID` | Deletes one copy of a component |
| `./lab.sh drill stop-db ID` | Deletes a database's current primary |
| `./lab.sh drill block-edge FROM TO` | Removes the network rule for one connection |
| `./lab.sh backup-drill ID` | Backs up, loses and restores a table, timed against RPO and RTO |
| `./lab.sh load` | k6 at {rate} requests a second for a minute |
| `./lab.sh results` | Prints the results to paste into CloudForge |

Each drill prints whether the request path survived and how long it took to recover. A drill
passes when the path recovers within {_limits(lab)[0]} seconds (the design's RTO, at most five
minutes).
Component ids in commands use dashes in place of underscores.

Every probe, drill and load test also adds one line to `lab-results.txt`. Run `./lab.sh results`
and paste the lines into the project's Lab evidence panel in CloudForge: the next export adds them
to the blueprint as lab evidence. The lines hold only the drill, its target, the result and the
measured seconds; nothing else in the paste is kept.

## What stands in for what

| In the design | In the lab |
|---|---|
{rows}

{chr(10).join(notes)}

## Credentials

`lab.sh up` writes random passwords to `.env` in this folder. They are lab-only: do not reuse
them, and do not reuse any production secret here.

## Use your own image

Replace the stub image for a component in `k8s/lab.yaml` or `compose.yaml`. Keep port 8080 and a
`/health` path, or change the probes to match.
"""


_MAKEFILE = """.PHONY: lab-up lab-probe lab-down lab-load
lab-up:
\tbash lab.sh up
lab-probe:
\tbash lab.sh probe
lab-load:
\tbash lab.sh load
lab-down:
\tbash lab.sh down
"""


def generate(ir: ArchitectureIR, catalog: Catalog) -> dict[str, str]:
    lab = _Lab(ir, catalog)
    if not lab.stubs:
        return {}
    stub_image = f"cloudforge-lab-stub:{catalog.version}"
    root = catalog.root / "lab"
    files = {
        "lab/README.md": _readme(lab),
        "lab/Makefile": _MAKEFILE,
        "lab/design.env": _design_env(lab, stub_image),
        "lab/lab.sh": (root / "lab.sh").read_text("utf-8"),
        "lab/kind.yaml": kind_config(lab),
        "lab/k8s/namespace.yaml": _namespace(),
        "lab/k8s/lab.yaml": kubernetes(lab, stub_image),
        "lab/k8s/observability.yaml": observability(lab),
        "lab/compose.yaml": compose(lab, stub_image),
        "lab/load.js": _load_script(lab),
        "lab/observability/prometheus-compose.yml": _prometheus_config(
            [f"{dns(n.id)}:8080" for n in lab.running if n.kind in STUB_KINDS | {"object_storage"}]
        ),
        "lab/observability/datasource.yaml": _plain(_DATASOURCE, sort_keys=False),
        "lab/observability/dashboards.yaml": _plain(_PROVIDER, sort_keys=False),
        "lab/observability/lab.json": json.dumps(_DASHBOARD, indent=2) + "\n",
        "lab/.yamllint": "---\nextends: default\nrules:\n  line-length:\n    max: 200\n"
        "  document-start: disable\n",
        "lab/.gitignore": ".env\n",
    }
    for name in ("Dockerfile", "stub.py"):
        files[f"lab/stub/{name}"] = (root / "stub" / name).read_text("utf-8")
    return files
