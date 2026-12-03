"""The whole project for one cloud: Terraform, plus Ansible when there are virtual machines."""

from cloudforge.catalog.loader import Catalog
from cloudforge.generate import ansible, aws, azure, gcp
from cloudforge.ir.models import ArchitectureIR

TERRAFORM = {"aws": aws.generate, "azure": azure.generate, "gcp": gcp.generate}
CLOUDS = tuple(TERRAFORM)


def build(cloud: str, ir: ArchitectureIR, catalog: Catalog) -> dict[str, str]:
    return TERRAFORM[cloud](ir, catalog) | ansible.generate(ir, catalog, cloud)
