"""The AI blueprint (AFR-15): ten sections built from the design and the engines.

The cloud blueprint's sections, with the eval plan, context budget and safety model in place of
the SLA and network sections. Every figure comes from an engine with its source; nothing here is
written by a model. The diagram source is Archify JSON, rendered in the sandbox.
"""

import json
from decimal import Decimal
from typing import Any

from cloudforge.ai.graph import Design
from cloudforge.ai.lab_evidence import AttachedEvals
from cloudforge.ai.lenses import LensData
from cloudforge.ai.library import credits, learning_path
from cloudforge.ai.priorities import load_ai_profiles
from cloudforge.ai.review import AiEvaluation, evaluate
from cloudforge.blueprint import pdf
from cloudforge.blueprint.archify import Diagram
from cloudforge.blueprint.document import Section, markdown, page
from cloudforge.generate.suppress import one_line

FOLDER = "blueprint"
# Archify's component types, from the catalog group of each kind.
_TYPES = {
    "interface": "frontend",
    "model": "backend",
    "knowledge": "database",
    "agent": "backend",
    "safety": "security",
    "platform": "cloud",
    "quality": "cloud",
    "operations": "cloud",
}
_LENSES = ("quality", "safety", "privacy", "reliability", "cost", "operations")
_SAFETY_KINDS = ("input_guardrail", "output_guardrail", "human_approval", "code_sandbox")


def _money(value: Decimal | None) -> str:
    return "no price" if value is None else f"USD {value.quantize(Decimal('0.01')):,}"


def _service(design: Design, lens: LensData, kind: str) -> str:
    found = lens.info.services.get(kind)
    return found.service if found and found.service else "your own code"


def architecture(design: Design, lens: LensData) -> Diagram:
    ir, catalog = design.ir, design.catalog
    file = "architecture.json"
    title = f"{ir.project.name}: AI design on {lens.info.title}"
    document: dict[str, Any] = {
        "schema_version": 1,
        "diagram_type": "architecture",
        "meta": {
            "title": title,
            "subtitle": f"{ir.project.name} ({ir.project.environment})",
            "output": file.replace(".json", ".html"),
            "feedback_links": False,
            "quality_profile": "standard",
        },
        "layout": {"mode": "auto"},
        "components": [
            {
                "id": node.id,
                "type": _TYPES[catalog.kinds[node.kind].group],
                "label": node.name,
                "sublabel": _service(design, lens, node.kind),
                "explanation": catalog.kinds[node.kind].title,
            }
            for node in ir.nodes
        ],
        "boundaries": [
            {"kind": "region", "label": lens.info.platform, "wraps": [n.id for n in ir.nodes]}
        ],
        "connections": [
            {
                "id": f"{edge.from_}-to-{edge.to}",
                "from": edge.from_,
                "to": edge.to,
                "label": edge.carries.replace("_", " "),
                "variant": "default",
            }
            for edge in ir.edges
        ],
    }
    return Diagram("architecture", file, title, document)


def _context(design: Design, lens: LensData) -> Section:
    ir = design.ir
    section = Section("1. Context and requirements")
    section.p(
        f"{ir.project.name} ({ir.project.environment}), owner {ir.project.owner}. Hosting option: "
        f"{lens.info.title} ({lens.info.platform}), figures checked {lens.info.checked}."
    )
    stated = ir.requirements.model_dump(exclude_none=True, mode="json")
    rows = [
        [k.replace("_", " "), one_line(json.dumps(v) if isinstance(v, list | dict) else str(v))]
        for k, v in stated.items()
        if v not in ([], "")
    ]
    section.table(["Requirement", "Stated"], rows)
    profiles = load_ai_profiles(design.catalog)
    section.items(
        [
            f"Priority {i}: {profiles[p].title}. {profiles[p].optimises_for}."
            for i, p in enumerate(ir.requirements.priorities, 1)
        ]
    )
    return section


def _components(design: Design, lens: LensData) -> Section:
    section = Section("3. Components")
    rows = []
    for node in design.ir.nodes:
        props = ", ".join(f"{k}={v}" for k, v in sorted(design.props(node.id).items()))
        kind = design.catalog.kinds[node.kind]
        rows.append([node.name, kind.title, _service(design, lens, node.kind), props])
    section.table(["Name", "Component", "Service", "Settings"], rows)
    return section


def _decisions(design: Design) -> Section:
    section = Section("4. Decisions")
    rows = [
        [d.topic, d.choice, one_line(d.why), "; ".join(d.alternatives)] for d in design.ir.decisions
    ]
    section.table(["Topic", "Choice", "Why", "Alternatives"], rows)
    if not rows:
        section.p("No decisions are recorded.")
    return section


def _review(found: AiEvaluation) -> Section:
    section = Section("5. Design review")
    review = found.review
    section.p(
        f"{review.high} high, {review.medium} medium and {review.low} low findings. A finding "
        "is one thing to look at; no findings does not make a design safe, accurate or compliant."
    )
    for lens in _LENSES:
        rows = [
            [f.severity, f.title, f.node_id or "", f.detail]
            for f in review.findings
            if f.lens == lens
        ]
        if rows:
            section.p(lens.capitalize())
            section.table(["Severity", "Finding", "Component", "Detail"], rows)
    return section


def _cost(found: AiEvaluation) -> Section:
    section = Section("6. Cost estimate")
    cost = found.cost
    section.p(
        f"{_money(cost.monthly_usd)} a month at list prices for the lines that have a price"
        + ("." if cost.complete else "; the estimate is incomplete, because some lines have none.")
        + f" Range {_money(cost.low_usd)} to {_money(cost.high_usd)}."
        " This is an estimate from the stated usage, not a quote."
    )
    rows = [
        [
            line.label,
            f"{line.quantity:,} {line.unit}",
            _money(line.monthly_usd),
            line.source_url or "",
            line.note or "",
        ]
        for line in cost.lines
    ]
    section.table(["Line", "Quantity", "Monthly", "Price source", "Note"], rows)
    return section


def _evals(design: Design, evidence: list[AttachedEvals]) -> Section:
    section = Section("7. Eval plan")
    need = design.ir.requirements
    if need.quality_metric or need.quality_target is not None:
        section.p(f"Target: {need.quality_metric or 'no metric named'} at {need.quality_target}.")
    rows = []
    for node in (n for n in design.ir.nodes if n.kind == "eval_suite"):
        p = design.props(node.id)
        tested = [design.nodes[e.to].name for e in design.ir.edges if e.from_ == node.id]
        rows.append(
            [
                node.name,
                str(p["cases"]),
                str(p["adversarial_cases"]),
                str(p["graders"]),
                str(p["threshold"]),
                "yes" if p["ci_gate"] else "no",
                ", ".join(tested),
            ]
        )
    section.table(
        ["Suite", "Examples", "Adversarial", "Graders", "Threshold", "Gates changes", "Tests"], rows
    )
    section.p(
        "Quality is measured, never predicted: nothing in this document says how good the answers "
        "are. Run the suite against the real model and record the result."
        if rows
        else "There is no eval suite, so the quality of this design is unknown."
    )
    measured = [
        [
            r.at,
            str(p.version),
            design.nodes[r.suite].name if r.suite in design.nodes else r.suite,
            r.describe(),
        ]
        for p in evidence
        for r in p.results
    ]
    if measured:
        section.p(
            "Measured by the starter's live eval run and pasted back, each against the design "
            "version shown. A result for an older version may not hold for this one."
        )
        section.table(["When", "Design version", "Suite", "Result"], measured)
    return section


def _budgets(found: AiEvaluation, design: Design) -> Section:
    section = Section("8. Context and latency budgets")
    rows = [
        [
            design.nodes[b.node_id].name,
            b.model or "no model on this option",
            "unknown" if b.window is None else f"{b.window:,}",
            f"{b.input_tokens:,}",
            f"{b.output_tokens:,}",
            "unknown" if b.headroom is None else f"{b.headroom:,}",
            b.largest or "",
            b.status,
        ]
        for b in found.context
    ]
    section.table(
        ["Model", "Mapped to", "Window", "Input", "Output", "Headroom", "Largest part", "Status"],
        rows,
    )
    for path in found.latency.paths:
        total = "unknown" if path.total_ms is None else f"{path.total_ms:,} ms"
        missing = f"; no figure for {', '.join(path.unknown)}" if path.unknown else ""
        section.p(f"From {path.entry}: total {total} from the stated figures{missing}.")
    section.items(found.latency.assumptions)
    return section


def _safety(found: AiEvaluation, design: Design) -> Section:
    section = Section("9. Safety model")
    need = design.ir.requirements
    section.p(
        f"Untrusted input: {need.untrusted_input}. Personal data: {need.personal_data}. "
        f"Data classification: {need.data_classification or 'not stated'}."
    )
    acts = [
        n
        for n in design.ir.nodes
        if n.kind in ("tool", "mcp_server") and design.props(n.id)["effect"] != "read"
    ]
    section.items([f"Can act: {n.name} ({design.props(n.id)['effect']})" for n in acts])
    rows = [
        [
            n.name,
            design.catalog.kinds[n.kind].title,
            ", ".join(f"{k}={v}" for k, v in sorted(design.props(n.id).items())),
        ]
        for n in design.ir.nodes
        if n.kind in _SAFETY_KINDS
    ]
    section.table(["Control", "Kind", "Settings"], rows)
    for path in found.availability.paths:
        pct = "unknown" if path.composite_pct is None else f"{path.composite_pct}%"
        section.p(f"Published SLAs on the path from {path.entry}: {pct}. {found.availability.note}")
    section.p("These controls reduce what can go wrong. They do not make the system safe.")
    return section


def _learning(found: AiEvaluation, design: Design) -> Section:
    section = Section("10. Learning path and credits")
    path = learning_path(
        design.ir, design.catalog, {f.title: f.lessons for f in found.review.findings}
    )
    section.p(
        f"Lessons of {path.source['title']} ({path.source['author']}, {path.source['licence']}) "
        "behind this design, in curriculum order. Lessons are linked, not copied."
    )
    section.table(
        ["Lesson", "Phase", "Title", "Link"],
        [[x.id, x.phase, x.title, x.url] for x in path.lessons],
    )
    section.items([f"{c.title}: {c.url}" for c in credits(design.catalog)])
    return section


def build(
    design: Design, lens: LensData, evidence: list[AttachedEvals] | None = None
) -> tuple[list[Section], Diagram]:
    found = evaluate(design, lens)
    diagram = architecture(design, lens)
    diagrams = Section("2. Diagram")
    diagrams.diagram(diagram)
    return [
        _context(design, lens),
        diagrams,
        _components(design, lens),
        _decisions(design),
        _review(found),
        _cost(found),
        _evals(design, evidence or []),
        _budgets(found, design),
        _safety(found, design),
        _learning(found, design),
    ], diagram


def generate(
    design: Design, lens: LensData, evidence: list[AttachedEvals] | None = None
) -> dict[str, str]:
    sections, diagram = build(design, lens, evidence)
    title = f"{design.ir.project.name} AI blueprint for {lens.info.title}"
    stamp = f"Generated by CloudForge from catalog {design.catalog.version}."
    return {
        f"{FOLDER}/README.md": markdown(title, sections, stamp),
        f"{FOLDER}/index.html": page(title, sections, stamp),
        f"{FOLDER}/blueprint.pdf": pdf.render(title, sections, stamp),
        f"{FOLDER}/diagrams/{diagram.file}": json.dumps(diagram.document, indent=2) + "\n",
    }
