"""Generated code for one node, for the inspector's code tab (brief section 7)."""

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from cloudforge.auth import charge
from cloudforge.deps import CatalogDep
from cloudforge.generate import ansible
from cloudforge.generate.addons import TERRAFORM
from cloudforge.generate.common import GenerationError
from cloudforge.generate.preview import snippets
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ratelimit import HEAVY

router = APIRouter(prefix="/v1/engines", tags=["engines"])


class Snippet(BaseModel):
    file: str
    context: str
    text: str


class Preview(BaseModel):
    node: str
    cloud: str
    snippets: list[Snippet]


@router.post("/preview", dependencies=[charge("engines", HEAVY)])
def preview(
    ir: ArchitectureIR,
    catalog: CatalogDep,
    node: str,
    cloud: Literal["aws", "azure", "gcp"] = "aws",
) -> Preview:
    """The generators' own output for one node; nothing is written by a model."""
    if node not in {n.id for n in ir.nodes}:
        raise HTTPException(404, f"no node {node} in this design")
    try:
        files = TERRAFORM[cloud](ir, catalog) | ansible.generate(ir, catalog, cloud)
    except GenerationError as error:
        raise HTTPException(422, str(error)) from error
    found = [Snippet(file=s.file, context=s.context, text=s.text) for s in snippets(files, node)]
    return Preview(node=node, cloud=cloud, snippets=found)
