"""Hand an AI design to the cloud designer (AFR-13).

On a cloud lens, "Design the hosting" creates a linked cloud project: the container platform
pattern, sized from the AI design's stated usage, with a secrets store for model credentials.
Terraform for it then comes from the existing cloud generators. Every sizing rule is recorded as
a decision in the new design, so nothing about the sizing is hidden.
"""

import math
from typing import Any

from cloudforge.agent.patterns import pattern_ops
from cloudforge.ai.graph import Design
from cloudforge.ai.lenses import LensData
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR, Placement, Project, Requirements
from cloudforge.ir.ops import OpList, apply_ops

PATTERN = "container_platform"
RPS_PER_INSTANCE = 25
"""A starting point for sizing, not a measurement: one instance per 25 requests a second at peak.
Model calls dominate the time of each request and run on the provider, so the app mostly waits."""
_UNNEEDED = ("events",)  # pattern parts an AI app does not need by default


def _tier(design: Design) -> str:
    """The tier most requests use, which decides the models the app is given access to."""
    models = [n for n in design.of("chat_model") if not design.is_fallback(n.id)]
    busiest = max(models, key=lambda n: design.usage(n.id)["request_share"], default=None)
    return str(design.props(busiest.id)["tier"]) if busiest else "balanced"


def _models(design: Design, service: str, ai_design: str) -> list[dict[str, Any]]:
    """The models part, whose Terraform lets the app call them without a stored key."""
    if not design.has("chat_model"):
        return []
    props = {"tier": _tier(design), "ai_design": ai_design}
    return [
        {"op": "add_node", "id": "models", "kind": "ai_model", "name": "AI models", "props": props},
        {"op": "connect", "from": service, "to": "models", "protocol": "https", "port": 443},
    ]


def hosting_design(
    design: Design, cloud: Catalog, lens: LensData, ai_design: str = ""
) -> ArchitectureIR:
    """``ai_design`` is the AI project's id, kept on the models part as the way back to it."""
    ai = design.ir
    need = ai.requirements
    rps = need.peak_requests_per_second
    target = need.availability_target_pct
    ir = ArchitectureIR(
        schema_version="1.0",
        project=Project(
            name=f"{ai.project.name} hosting"[:200],
            environment=ai.project.environment,
            owner=ai.project.owner,
        ),
        requirements=Requirements(
            workload_type="web_api",
            requests_per_second_peak=None if rps is None else math.ceil(rps),
            availability_target_pct=target,
            data_classification=need.data_classification,
            compliance=need.compliance,
            data_residency=need.data_residency,
            budget_monthly_usd=None,
            team_ops_maturity=need.team_ai_maturity,
        ),
        placement=Placement(primary_region=ai.placement.primary_region),
    )
    ir = apply_ops(ir, pattern_ops(ir, cloud, PATTERN, {}), cloud)
    service = next(n for n in ir.nodes if n.kind == "container_service")
    smallest = 2 if target is not None and target >= 99.9 else 1
    largest = max(smallest, math.ceil((rps or 0) / RPS_PER_INSTANCE), 2)
    ops: list[dict[str, Any]] = [
        {"op": "remove_node", "id": node_id}
        for node_id in _UNNEEDED
        if node_id in {n.id for n in ir.nodes}
    ]
    ops += [
        {
            "op": "update_node",
            "id": service.id,
            "name": "AI app",
            "props": {"min_instances": smallest, "max_instances": largest},
        },
        {"op": "add_node", "id": "model_keys", "kind": "secrets", "name": "Model credentials"},
        {"op": "connect", "from": service.id, "to": "model_keys", "protocol": "https", "port": 443},
        *_models(design, service.id, ai_design),
        {
            "op": "record_decision",
            "topic": "Hosts an AI design",
            "choice": f"{ai.project.name} on {lens.info.title}",
            "why": (
                "Created from the AI design to run its app code. Model calls go to "
                f"{lens.info.platform}; their cost and limits are in the AI design, not here."
            ),
        },
        {
            "op": "record_decision",
            "topic": "App instances",
            "choice": f"{smallest} to {largest}",
            "why": (
                f"Peak of {rps if rps is not None else 'no stated'} requests a second at one "
                f"instance per {RPS_PER_INSTANCE}, and at least two for a target of 99.9% or more. "
                "A starting point; load test it."
            ),
        },
    ]
    if any(n.kind == "vector_index" for n in ai.nodes):
        found = lens.info.services.get("vector_index")
        managed = found.service if found and found.service else "a managed index"
        ops.append(
            {
                "op": "record_decision",
                "topic": "Vector index",
                "choice": f"{managed} from the AI design",
                "why": "The AI design prices and reviews the index on this lens.",
                "alternatives": ["pgvector on this design's PostgreSQL database"],
            }
        )
    return apply_ops(ir, OpList.validate_python(ops), cloud)
