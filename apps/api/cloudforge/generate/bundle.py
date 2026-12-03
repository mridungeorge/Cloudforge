"""The whole project for one cloud: Terraform, Ansible when there are virtual machines, the local
lab, and the blueprint that documents them."""

from cloudforge.blueprint import bundle as blueprint
from cloudforge.catalog.loader import Catalog
from cloudforge.generate import ansible, aws, azure, gcp, lab, suppress
from cloudforge.generate.stamp import STAMP, stamp
from cloudforge.ir.models import ArchitectureIR
from cloudforge.lab_evidence import Evidence

TERRAFORM = {"aws": aws.generate, "azure": azure.generate, "gcp": gcp.generate}
CLOUDS = tuple(TERRAFORM)


def build(
    cloud: str,
    ir: ArchitectureIR,
    catalog: Catalog,
    narrator: blueprint.Narrator | None = None,
    evidence: Evidence | None = None,
) -> dict[str, str]:
    files = suppress.apply(TERRAFORM[cloud](ir, catalog), ir)
    files |= ansible.generate(ir, catalog, cloud)
    files |= lab.generate(ir, catalog)
    files |= blueprint.generate(ir, catalog, cloud, list(files), narrator, evidence)
    return files | {STAMP: stamp(ir, catalog, cloud, files)}
