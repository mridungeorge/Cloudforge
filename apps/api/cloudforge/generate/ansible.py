"""Ansible for designs with virtual machines (brief section 9). Deterministic.

Terraform provisions and Ansible configures; nothing here creates a cloud resource.
"""

from pathlib import Path
from typing import Any

import yaml

from cloudforge.catalog.loader import Catalog
from cloudforge.generate.common import Design, GenerationError, slug
from cloudforge.ir.models import ArchitectureIR, Node

COLLECTIONS = {
    "ansible.posix": "2.2.2",
    "community.general": "14.1.0",
}
CLOUD_COLLECTIONS = {
    "aws": {"amazon.aws": "12.1.0"},
    "azure": {"azure.azcollection": "4.3.0"},
    "gcp": {"google.cloud": "1.16.0"},
}
# Where SSH may come from. AWS Session Manager needs no inbound port at all.
IAP_RANGE = "35.235.240.0/20"


def _yaml(data: Any) -> str:
    return "---\n" + yaml.safe_dump(data, sort_keys=False, width=100)


def _inventory(
    cloud: str, environment: str, region: str, singles: bool = False
) -> tuple[str, dict[str, Any]]:
    if cloud == "aws":
        return "aws_ec2.yml", {
            "plugin": "amazon.aws.aws_ec2",
            "regions": [region],
            "filters": {"tag:environment": environment, "instance-state-name": "running"},
            "hostnames": ["instance-id"],
            "keyed_groups": [{"key": "tags.role", "prefix": "role"}],
        }
    if cloud == "azure":
        single = {"include_vm_resource_groups": ["*"]} if singles else {}
        return "azure_rm.yml", single | {
            "plugin": "azure.azcollection.azure_rm",
            "auth_source": "auto",
            "include_vmss_resource_groups": ["*"],
            "plain_host_names": True,
            "exclude_host_filters": [
                f"tags.get('environment') != '{environment}'",
                "powerstate != 'running'",
            ],
            "keyed_groups": [{"key": "tags.role | default('none')", "prefix": "role"}],
        }
    return "gcp_compute.yml", {
        "plugin": "google.cloud.gcp_compute",
        "auth_kind": "application",
        "projects": ["{{ lookup('ansible.builtin.env', 'GCP_PROJECT') }}"],
        "filters": [f"labels.environment = {environment}"],
        "hostnames": ["name"],
        "keyed_groups": [{"key": "labels.role", "prefix": "role"}],
    }


def _group_vars(cloud: str, region: str, network_cidr: str | None) -> dict[str, Any]:
    if cloud == "aws":
        return {
            "ansible_connection": "amazon.aws.aws_ssm",
            "ansible_aws_ssm_region": region,
            "ansible_aws_ssm_bucket_name": (
                "{{ lookup('ansible.builtin.env', 'ANSIBLE_SSM_BUCKET') }}"
            ),
            "baseline_ssh_sources": [],
        }
    if cloud == "azure":
        return {
            "ansible_user": "azureuser",
            "baseline_ssh_sources": [network_cidr] if network_cidr else [],
        }
    return {
        "ansible_ssh_common_args": (
            "-o ProxyCommand='gcloud compute start-iap-tunnel %h %p --listen-on-stdin "
            "--zone={{ zone }}'"
        ),
        "baseline_ssh_sources": [IAP_RANGE],
    }


ACCESS = {
    "aws": (
        "Connections use Systems Manager Session Manager, so no inbound port is opened. Install\n"
        "the Session Manager plugin, and set `ANSIBLE_SSM_BUCKET` to a private S3 bucket that the\n"
        "connection can use to move files. Terraform does not create that bucket."
    ),
    "azure": (
        "No Azure Bastion is created. Run Ansible from a machine inside the virtual network,\n"
        "with the private key that matches `admin_ssh_public_key`."
    ),
    "gcp": (
        "Connections go through Identity-Aware Proxy with `gcloud`. Set `GCP_PROJECT`, and use an\n"
        "account that has the IAP tunnel and OS Login administrator roles."
    ),
}


_PACKAGE = (
    "set `baseline_log_package_url` and `baseline_log_package_checksum` (`sha256:` and the\n"
    "  digest of the file you checked) to the {} package for Ubuntu 24.04."
)
LOG_NOTES = {
    "aws": "- Log shipping is off until you " + _PACKAGE.format("amazon-cloudwatch-agent"),
    "gcp": "- Log shipping is off until you " + _PACKAGE.format("google-cloud-ops-agent"),
    "azure": (
        "- Log shipping to Azure Monitor is not configured: its agent is a VM extension, which\n"
        "  these machines do not allow."
    ),
}


def _app_values(d: Design, node: Node) -> dict[str, str]:
    incoming = d.into(node.id, "load_balancer_http")
    port, protocol, path = 80, "http", "/"
    if incoming:
        edge, balancer = incoming[0]
        assert balancer is not None
        protocol = edge.protocol if edge.protocol in ("http", "https") else "http"
        port = edge.port or (443 if protocol == "https" else 80)
        path = d.props(balancer)["health_check_path"]
    return {
        "__ROLE__": node.id,
        "__PORT__": str(port),
        "__PROTOCOL__": protocol,
        "__HEALTH_PATH__": path,
    }


def _log_shipping(templates: Path, cloud: str, files: dict[str, str]) -> None:
    """Add the chosen cloud's log agent tasks to the baseline role."""
    extra = templates / "logs" / cloud
    role = "config/roles/baseline"
    for source in sorted(extra.rglob("*"), key=lambda p: p.parts):
        if source.is_file() and source.name != "handlers.yml":
            files[f"{role}/{source.relative_to(extra).as_posix()}"] = source.read_text("utf-8")
    handlers = extra / "handlers.yml"
    if handlers.exists():
        path = f"{role}/handlers/main.yml"
        files[path] = files[path].rstrip("\n") + "\n\n" + handlers.read_text("utf-8")


def generate(ir: ArchitectureIR, catalog: Catalog, cloud: str) -> dict[str, str]:
    """Return the files under config/, or nothing when the design has no virtual machines."""
    d = Design(ir, catalog)
    machines = d.of("vm_single", "vm_group")
    if not machines:
        return {}
    for node in machines:
        if node.id == "baseline" or "-" in node.id:
            raise GenerationError(
                f"{node.id}: rename the node; Ansible role names cannot be 'baseline' or use '-'"
            )

    environment = ir.project.environment
    region = getattr(catalog.regions[ir.placement.primary_region], cloud)
    network = next(iter(d.of("network")), None)
    cidr = d.props(network)["cidr"] if network else None
    templates = catalog.root / "ansible"
    files: dict[str, str] = {}

    # Sorted by parts, which compare case-sensitively everywhere: sorting Path objects ignores case
    # on Windows only, so README.md moved and the same design gave a different bundle on Linux.
    for source in sorted((templates / "roles" / "baseline").rglob("*"), key=lambda p: p.parts):
        if source.is_file():
            relative = source.relative_to(templates).as_posix()
            files[f"config/{relative}"] = source.read_text("utf-8")
    _log_shipping(templates, cloud, files)

    app_files = (p for p in (templates / "app").rglob("*") if p.is_file())
    app_templates = sorted(app_files, key=lambda p: p.parts)
    for node in machines:
        values = _app_values(d, node)
        for source in app_templates:
            text = source.read_text("utf-8")
            for key, value in values.items():
                text = text.replace(key, value)
            relative = source.relative_to(templates / "app").as_posix()
            files[f"config/roles/{node.id}/{relative}"] = text

    inventory_name, inventory = _inventory(cloud, environment, region, bool(d.of("vm_single")))
    base = f"config/inventories/{environment}"
    files[f"{base}/{inventory_name}"] = _yaml(inventory)
    shared = _group_vars(cloud, region, cidr)
    if cloud == "aws":
        # The log group Terraform creates, named after its `name` variable.
        prefix = slug(f"{ir.project.name}-{environment}")[:20].rstrip("-")
        shared["baseline_log_group"] = f"/{prefix}/machines"
    files[f"{base}/group_vars/all.yml"] = _yaml(shared)
    for node in machines:
        files[f"{base}/group_vars/role_{node.id}.yml"] = (
            f"---\n# ir node: {node.id}\n# Override the {node.id} role's defaults here.\n{{}}\n"
        )

    groups = ":".join(f"role_{n.id}" for n in machines)
    files["config/playbooks/baseline.yml"] = _yaml(
        [{"name": "Harden every machine", "hosts": groups, "become": True, "roles": ["baseline"]}]
    )
    files["config/playbooks/app.yml"] = _yaml(
        [
            {
                "name": f"Configure the {n.id} machines",
                "hosts": f"role_{n.id}",
                "become": True,
                "roles": [n.id],
            }
            for n in machines
        ]
    )
    files["config/playbooks/site.yml"] = (
        "---\n- name: Apply the baseline\n  ansible.builtin.import_playbook: baseline.yml\n\n"
        "- name: Configure applications\n  ansible.builtin.import_playbook: app.yml\n"
    )

    wanted = COLLECTIONS | CLOUD_COLLECTIONS[cloud]
    files["config/requirements.yml"] = _yaml(
        {"collections": [{"name": k, "version": v} for k, v in sorted(wanted.items())]}
    )
    files["config/ansible.cfg"] = (
        "[defaults]\n"
        f"inventory = inventories/{environment}/{inventory_name}\n"
        "roles_path = roles\n"
        "interpreter_python = auto_silent\n"
        "host_key_checking = True\n\n"
        "[inventory]\n"
        f"enable_plugins = {inventory['plugin']}, host_list, yaml\n"
    )

    roles = ["baseline"] + [n.id for n in machines]
    test_vars = {f"{r}_manage_services": False for r in roles} | {
        f"{r}_manage_firewall": False for r in roles
    }
    files["config/molecule/default/molecule.yml"] = _yaml(
        {
            "driver": {"name": "docker"},
            "platforms": [{"name": "ubuntu", "image": "ubuntu:24.04", "command": "sleep infinity"}],
            "provisioner": {"name": "ansible"},
        }
    )
    files["config/molecule/default/converge.yml"] = _yaml(
        [
            {
                "name": "Converge every role",
                "hosts": "all",
                "become": True,
                "gather_facts": True,
                # A plain container has no service manager and no kernel firewall.
                "vars": test_vars,
                "roles": roles,
            }
        ]
    )
    files["config/.ansible-lint"] = "---\nprofile: production\noffline: true\n"
    files["config/.yamllint"] = _yaml(
        {
            "extends": "default",
            "rules": {
                "line-length": {"max": 120},
                "comments": {"min-spaces-from-content": 1},
                "comments-indentation": False,
                "braces": {"max-spaces-inside": 1},
                "octal-values": {"forbid-implicit-octal": True, "forbid-explicit-octal": True},
                "indentation": {"spaces": 2, "indent-sequences": "consistent"},
            },
        }
    )
    files["config/README.md"] = f"""# Configuration (Ansible)

Run after Terraform has created the machines. Hosts are found from their `role` and
`environment` tags; there is no static inventory.

## Access

{ACCESS[cloud]}

## Run

1. `ansible-galaxy collection install -r requirements.yml`
2. `ansible-playbook playbooks/site.yml`

## Not covered

{LOG_NOTES[cloud]}
- The application roles serve a placeholder health check only.
- Molecule's test container has no service manager or kernel firewall, so those tasks are
  skipped there and have only been checked by lint and syntax check.
"""
    return files
