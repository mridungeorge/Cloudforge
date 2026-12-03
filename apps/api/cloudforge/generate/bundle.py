"""The whole project for one cloud: Terraform, Ansible when there are virtual machines, and the
local lab."""

from cloudforge.catalog.loader import Catalog
from cloudforge.generate import ansible, aws, azure, gcp, lab
from cloudforge.ir.models import ArchitectureIR

TERRAFORM = {"aws": aws.generate, "azure": azure.generate, "gcp": gcp.generate}
CLOUDS = tuple(TERRAFORM)


def build(cloud: str, ir: ArchitectureIR, catalog: Catalog) -> dict[str, str]:
    files = TERRAFORM[cloud](ir, catalog) | ansible.generate(ir, catalog, cloud)
    return files | lab.generate(ir, catalog)
