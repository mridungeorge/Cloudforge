"""The blueprint document (brief section 14): ten sections built from the IR and the engines.

Every figure comes from an engine with its source; nothing here is written by a model. The same
blocks render to Markdown (kept in the repository next to the code) and to one HTML page that
links the Archify diagrams rendered in the sandbox.
"""

import html
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, cast

from cloudforge.availability.engine import Availability, PathResult
from cloudforge.blueprint.archify import Diagram
from cloudforge.catalog.loader import Catalog
from cloudforge.engines_api import (
    CLOUDS,
    Cloud,
    environment_figures,
    price_book,
)
from cloudforge.generate.suppress import one_line
from cloudforge.ir.models import INTERNET, ArchitectureIR
from cloudforge.lab_evidence import Evidence, describe
from cloudforge.pricing.engine import Estimate
from cloudforge.priorities import load_profiles
from cloudforge.review.controls import load_controls
from cloudforge.review.engine import Review, evaluate_design

CLOUD_NAMES = {"aws": "AWS", "azure": "Azure", "gcp": "Google Cloud"}
_LENSES = ("availability", "reliability", "confidentiality", "identity", "cost", "operations")
ACCEPTED_RISK = "accepted risk"  # a decision whose topic starts with this records an accepted risk


@dataclass
class Section:
    title: str
    blocks: list[tuple[str, Any]] = field(default_factory=list)

    def p(self, text: str) -> None:
        self.blocks.append(("p", text))

    def items(self, values: list[str]) -> None:
        if values:
            self.blocks.append(("ul", values))

    def table(self, head: list[str], rows: list[list[str]]) -> None:
        if rows:
            self.blocks.append(("table", (head, rows)))

    def diagram(self, item: Diagram) -> None:
        self.blocks.append(("diagram", item))


def _money(value: Decimal | None) -> str:
    return "no price" if value is None else f"USD {value.quantize(Decimal('0.01')):,}"


def _pct(value: Decimal | None) -> str:
    return "unknown" if value is None else f"{value}%"


def _props(ir: ArchitectureIR, catalog: Catalog, node_id: str) -> str:
    node = next(n for n in ir.nodes if n.id == node_id)
    props = catalog.resolve_props(node.kind, node.props)
    return ", ".join(f"{k} {v}" for k, v in props.items() if v != "") or "defaults"


def _context(ir: ArchitectureIR, catalog: Catalog, cloud: str) -> Section:
    section = Section("1. Context, requirements and priorities")
    project = ir.project
    region = catalog.regions[ir.placement.primary_region]
    section.p(
        f"{project.name} ({project.environment}) on {CLOUD_NAMES[cloud]}, primary region "
        f"{getattr(region, cloud)} ({region.title}) across {ir.placement.zones} zones. "
        f"Disaster recovery: {ir.placement.dr_strategy.replace('_', ' ')}"
        + (f" to {ir.placement.dr_region}." if ir.placement.dr_region else ".")
    )
    stated = ir.requirements.model_dump(exclude_none=True, exclude={"priorities"})
    section.table(
        ["Requirement", "Value"],
        [
            [k.replace("_", " "), ", ".join(map(str, v)) if isinstance(v, list) else str(v)]
            for k, v in stated.items()
            if v != []
        ],  # fmt: skip
    )
    profiles = load_profiles(catalog)
    ranking = [f"{i}. {profiles[p].title}: {profiles[p].optimises_for}"
               for i, p in enumerate(ir.requirements.priorities, start=1)]  # fmt: skip
    if ranking:
        section.p("Ranked priorities:")
        section.items(ranking)
    else:
        section.p("No priorities were ranked.")
    return section


def _diagrams(diagrams: list[Diagram]) -> Section:
    section = Section("2. Diagrams")
    section.p("Rendered by Archify from the design model; each file passed `archify validate`.")
    for item in diagrams:
        section.diagram(item)
    return section


def _components(ir: ArchitectureIR, catalog: Catalog, cloud: str) -> Section:
    section = Section("3. Components")
    reasons = {}
    for decision in ir.decisions:
        for node in ir.nodes:
            if node.name.lower() in decision.topic.lower() and node.id not in reasons:
                reasons[node.id] = decision.why
    rows = []
    for node in ir.nodes:
        kind = catalog.kinds[node.kind]
        service = catalog.service_name(node.kind, node.props, cloud)
        rows.append([node.name, kind.title, service, _props(ir, catalog, node.id),
                     reasons.get(node.id, "No decision recorded")])  # fmt: skip
    section.table(["Component", "Kind", "Service", "Size and settings", "Reason"], rows)
    return section


def _decisions(ir: ArchitectureIR) -> Section:
    section = Section("4. Architecture decision records")
    if not ir.decisions:
        section.p("No decisions have been recorded.")
    for number, decision in enumerate(ir.decisions, start=1):
        section.p(
            f"ADR {number}: {decision.topic}. Decision: {decision.choice}. Why: {decision.why}"
        )
        section.items([f"Rejected: {a}" for a in decision.alternatives])
    return section


def _compliance(ir: ArchitectureIR, review: Review, catalog: Catalog, section: Section) -> None:
    """For the frameworks in scope, the controls each finding helps with (section 20)."""
    scope = ir.requirements.compliance
    if not scope:
        return
    frameworks = load_controls(catalog.root).frameworks
    mapped = [f for f in scope if f in frameworks]
    section.p(
        "Compliance map for "
        + (", ".join(frameworks[f].title for f in mapped) or "the stated frameworks")
        + ": the controls each finding helps with. This does not show that the design complies;"
        " certification is outside CloudForge."
    )
    rows = sorted({
        (f.rule_id, f.title, frameworks[c.framework].title, f"{c.control} {c.title}")
        for f in review.findings
        for c in f.controls
        if c.framework in mapped
    })  # fmt: skip
    section.table(["Rule", "Finding", "Framework", "Control"], [list(r) for r in rows])
    if mapped and not rows:
        section.p("No open finding maps to a control in these frameworks.")
    for name in scope:
        if name not in frameworks:
            section.p(f"{name} has no control map in this catalog.")


def _review(ir: ArchitectureIR, review: Review, unchecked: str | None, catalog: Catalog) -> Section:
    section = Section("5. Review results")
    section.p(f"{review.high} high, {review.medium} medium and {review.low} low findings.")
    if unchecked:
        section.p(unchecked)
    names = {n.id: n.name for n in ir.nodes}
    for lens in _LENSES:
        found = [f for f in review.findings if f.lens == lens]
        if found:
            section.p(f"{lens.capitalize()}:")
            section.items([f"[{f.severity}] {f.rule_id} {f.title}"
                           + (f" ({names.get(f.node_id, f.node_id)})" if f.node_id else "")
                           + f": {f.detail}" for f in found])  # fmt: skip
    accepted = [d for d in ir.decisions if d.topic.lower().startswith(ACCEPTED_RISK)]
    section.p("Accepted risks:" if accepted else "No risks have been accepted.")
    section.items([f"{d.topic}: {d.why}" for d in accepted])
    if ir.suppressions:
        section.p("Suppressed security checks, each with its written reason:")
        section.items([f"{s.check}: {one_line(s.reason)}" for s in ir.suppressions])
    _compliance(ir, review, catalog, section)
    return section


def _cost(cost: Estimate | None, cloud: str) -> Section:
    section = Section("6. Cost estimate")
    if cost is None:
        section.p(f"CloudForge has no price book for {CLOUD_NAMES[cloud]} in this region yet, "
                  "so this blueprint carries no cost figures.")  # fmt: skip
        return section
    totals = cost.totals
    section.p(f"{cost.label}. A month in {cost.currency}, region {cost.region}, catalog "
              f"{cost.catalog_version}.")  # fmt: skip
    section.table(
        ["Basis", "A month"],
        [["On demand", _money(totals.on_demand)], ["1-year commitment", _money(totals.reserved_1y)],
         ["3-year commitment", _money(totals.reserved_3y)]],
    )  # fmt: skip
    if cost.low and cost.high:
        section.p(
            f"Range on demand: {_money(cost.low.on_demand)} to {_money(cost.high.on_demand)}."
        )
    if fx := cost.fx:
        section.p(f"In {fx.currency}: on demand {_money(fx.totals.on_demand)}, 1-year commitment "
                  f"{_money(fx.totals.reserved_1y)}, 3-year commitment "
                  f"{_money(fx.totals.reserved_3y)}. Rate {fx.rate} {fx.currency} per "
                  f"{cost.currency}, dated {fx.rate_date}, {fx.source}: {fx.source_url}."
                  + (" This rate is out of date." if fx.stale else ""))  # fmt: skip
    section.table(
        ["Item", "Service", "On demand", "Source"],
        [[line.label, line.service, _money(line.on_demand),
          line.source_url or line.status.replace("_", " ")] for line in cost.lines],
    )  # fmt: skip
    section.p("Assumptions:")
    section.items(cost.assumptions)
    if cost.unavailable:
        section.p("Not priced:")
        section.items(cost.unavailable)
    return section


def _environments(ir: ArchitectureIR, catalog: Catalog, cloud: str, section: Section) -> Section:
    """What every environment costs, after the design's own estimate."""
    if not ir.environments:
        return section
    rows = environment_figures(ir, catalog, cast(Cloud, cloud))
    section.p("Environments. Each is built from the same modules; a small one has one copy of "
              "each scaled part and no standby. Usage other than instance hours is priced as "
              "in the design.")  # fmt: skip
    section.table(
        ["Environment", "Size", "On demand a month", "Availability"],
        [[r.id, r.size, _money(r.monthly) + ("" if r.complete or r.monthly is None
                                              else " (incomplete)"),
          _pct(r.availability_pct)] for r in rows],
    )  # fmt: skip
    return section


def _availability(ir: ArchitectureIR, found: Availability | None, cloud: str) -> Section:
    section = Section("7. Availability")
    if found is None:
        section.p(f"CloudForge has no SLA figures for {CLOUD_NAMES[cloud]} yet, so this blueprint "
                  "carries no availability figures.")  # fmt: skip
        return section
    names = {n.id: n.name for n in ir.nodes} | {INTERNET: "Internet"}
    minutes = found.downtime_minutes_month
    downtime = "" if minutes is None else f"; about {minutes} minutes a month of downtime allowed"
    section.p(
        f"Composite availability {_pct(found.composite_pct)} against a target of "
        f"{_pct(found.target_pct)}{downtime}."
    )

    def fix(path: PathResult) -> str:
        change = path.cheapest_change
        if path.meets_target is not False:
            return "-"
        if change is None:
            return "no redundancy change improves it"
        cost = (
            "" if change.extra_usd_month is None else f", USD {change.extra_usd_month:.2f} a month"
        )
        short = "" if change.meets_target else ", still short of the target"
        return f"{change.description}: {_pct(change.composite_pct)}{cost}{short}"

    section.table(
        ["Request path", "Composite", "Downtime minutes a month", "Weakest component",
         "Cheapest change to meet the target"],
        [[" -> ".join(names[n] for n in path.nodes), _pct(path.composite_pct),
          "-" if path.downtime_minutes_month is None else str(path.downtime_minutes_month),
          names.get(path.weakest or "", "-"), fix(path)] for path in found.paths],
    )  # fmt: skip
    section.table(
        ["Component", "Recovery mechanism", "RPO minutes", "RPO met", "Source"],
        [[names[r.node_id], r.mechanism, str(r.rpo_minutes), str(r.rpo_met), r.source_url or "-"]
         for r in found.recovery],
    )  # fmt: skip
    section.p(f"RTO met: {found.rto_met}. SLA figures checked on {found.sla_checked_on}.")
    spofs = [f"{names.get(s['node_id'], 'Design')}: {s['reason']}"
             for s in found.single_points_of_failure]  # fmt: skip
    section.p("Single points of failure:" if spofs else "No single points of failure found.")
    section.items(spofs)
    section.items(found.notes)
    section.p(found.caveat)
    return section


def _security(ir: ArchitectureIR, catalog: Catalog) -> Section:
    section = Section("8. Security and identity")
    names = {n.id: n.name for n in ir.nodes} | {INTERNET: "Internet"}
    tiers = [n for n in ir.nodes if n.kind == "subnet_tier"]
    section.p("Network boundaries:")
    section.items(
        [f"{t.name}: {catalog.resolve_props(t.kind, t.props)['tier']} tier, holding "
         + (", ".join(n.name for n in ir.nodes if n.parent == t.id) or "nothing")
         for t in tiers] or ["No subnets: the design uses managed services only."]
    )  # fmt: skip
    public = [f"{names[e.from_]} -> {names[e.to]} ({e.protocol.upper()} {e.port})"
              for e in ir.edges if e.exposure == "public" or e.from_ == INTERNET]  # fmt: skip
    section.p("Public entry points:")
    section.items(public or ["None"])
    kinds = {n.kind for n in ir.nodes}
    section.items(
        [
            "Encryption: every store is encrypted at rest and every listener uses TLS"
            + (", with a customer-managed key." if "kms_key" in kinds else "."),
            "Roles: "
            + ("one workload identity per service." if "workload_identity" in kinds
               else "no workload identity component; add one per service."),
            "Secrets: "
            + ("held in the secrets store, never in code or state files." if "secrets" in kinds
               else "no secrets store in the design."),
            "Audit: "
            + ("logs kept by the monitoring component." if "observability" in kinds
               else "no monitoring component; add one to keep audit logs."),
        ]
    )  # fmt: skip
    return section


def _runbook(ir: ArchitectureIR, catalog: Catalog) -> Section:
    section = Section("9. Operations runbook")
    kinds = {n.kind for n in ir.nodes}
    section.p("Deploy:")
    section.items([
        "Review `terraform plan` for the environment in `envs/`, then apply it with your own "
        "credentials; CloudForge never applies.",
        "Run the local lab (`lab/lab.sh up`) first to rehearse the request path.",
    ])  # fmt: skip
    section.p("Roll back:")
    section.items([
        "Revert the change in Git and apply the previous commit's plan.",
        "Application releases roll back by redeploying the previous image or package.",
    ])  # fmt: skip
    restore = []
    for node in ir.nodes:
        props = catalog.resolve_props(node.kind, node.props)
        if node.kind == "sql_database":
            restore.append(f"{node.name}: point-in-time restore within "
                           f"{props['backup_retention_days']} days to a new instance, then switch "
                           "the connection.")  # fmt: skip
        elif node.kind == "nosql_database" and props.get("point_in_time_recovery"):
            restore.append(f"{node.name}: point-in-time restore to a new table.")
        elif node.kind == "object_storage" and props.get("versioning"):
            restore.append(f"{node.name}: restore earlier object versions.")
    if "backup_policy" in kinds:
        restore.append(
            "Backup vault: restore a recovery point; rehearse with `lab/lab.sh backup-drill ID`."
        )
    section.p("Restore from backup:")
    section.items(restore or ["Nothing in the design keeps backups; add a backup policy."])
    section.p("Fail over:")
    placement = ir.placement
    section.items([f"Zones: the design runs in {placement.zones} zones; a lost zone is absorbed "
                   "by the others. Rehearse with `lab/lab.sh drill drain-zone ZONE`.",
                   f"Region: {placement.dr_strategy.replace('_', ' ')}"
                   + (f" to {placement.dr_region}." if placement.dr_region else
                      "; no second region is configured.")])  # fmt: skip
    scale = []
    for node in ir.nodes:
        props = catalog.resolve_props(node.kind, node.props)
        for low, high in (("min_instances", "max_instances"), ("min_nodes", "max_nodes")):
            if low in props:
                scale.append(f"{node.name}: scales between {props[low]} and {props[high]}.")
    section.p("Scale:")
    section.items(scale or ["Managed services scale on their own within their quotas."])
    return section


def _bundle(files: list[str]) -> Section:
    section = Section("10. Code bundle")
    groups: dict[str, int] = {}
    for name in files:
        top = name.split("/")[0]
        groups[top] = groups.get(top, 0) + 1
    section.p("This blueprint ships with the code that builds the design; every file passed the "
              "sandbox checks before the bundle could be downloaded.")  # fmt: skip
    section.table(["Folder", "Files"], [[k, str(v)] for k, v in sorted(groups.items())])
    return section


def _evidence(evidence: Evidence) -> Section:
    section = Section("11. Lab evidence")
    section.p("Results from the local lab in this bundle, run on the owner's own machine and "
              "pasted back into CloudForge. The lab shows wiring and failure behaviour; it says "
              "nothing about cloud SLAs, IAM or cost. Each figure is the lab's own measurement, "
              "identified by the time it was recorded.")  # fmt: skip
    rows = [
        [r.at, str(paste.version), r.drill, r.target, r.result, describe(r)]
        for paste in evidence.pastes
        for r in paste.results
    ]
    section.table(
        ["Recorded (UTC)", "Design version", "Check", "Target", "Result", "Measured"], rows
    )
    if any(paste.version != evidence.version for paste in evidence.pastes):
        section.p(f"Some results were recorded against an earlier design version than this one "
                  f"(version {evidence.version}); run the lab again to confirm them.")  # fmt: skip
    return section


def build(
    ir: ArchitectureIR,
    catalog: Catalog,
    cloud: str,
    diagrams: list[Diagram],
    files: list[str],
    evidence: Evidence | None = None,
) -> list[Section]:
    if cloud in CLOUDS:
        book = price_book(ir, catalog, cloud)
        cost, availability, review = evaluate_design(ir, catalog, book, cloud)
        unchecked = None
    else:
        cost, availability = None, None
        review = evaluate_design(ir, catalog, None, "aws")[2]
        unchecked = (f"Only design rules were checked: {CLOUD_NAMES[cloud]} has no prices or SLA "
                     "figures yet.")  # fmt: skip
    return [
        _context(ir, catalog, cloud),
        _diagrams(diagrams),
        _components(ir, catalog, cloud),
        _decisions(ir),
        _review(ir, review, unchecked, catalog),
        _environments(ir, catalog, cloud, _cost(cost, cloud)),
        _availability(ir, availability, cloud),
        _security(ir, catalog),
        _runbook(ir, catalog),
        _bundle(files),
    ] + ([_evidence(evidence)] if evidence and evidence.pastes else [])


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def markdown(title: str, sections: list[Section], stamp: str) -> str:
    printable = "A printable copy is in [blueprint.pdf](blueprint.pdf)."
    out = [f"# {title}", "", stamp, "", printable, ""]
    for section in sections:
        out += [f"## {section.title}", ""]
        for kind, value in section.blocks:
            if kind == "p":
                out += [value, ""]
            elif kind == "ul":
                out += [f"- {item}" for item in value] + [""]
            elif kind == "table":
                head, rows = value
                out += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
                out += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows] + [""]
            elif kind == "diagram":
                page = value.file.replace(".json", ".html")
                out += [f"- [{value.title}](diagrams/{page})"]
        if section.blocks and section.blocks[-1][0] == "diagram":
            out.append("")
    return "\n".join(out).rstrip() + "\n"


_CSS = """
body{font:15px/1.5 system-ui,sans-serif;max-width:980px;margin:2rem auto;padding:0 1rem}
body{color:#0f172a}
h1{font-size:1.7rem}h2{font-size:1.25rem;margin-top:2.2rem;border-bottom:1px solid #cbd5e1}
table{border-collapse:collapse;width:100%;margin:.5rem 0 1rem;font-size:.9rem}
th,td{border:1px solid #cbd5e1;padding:.3rem .5rem;text-align:left;vertical-align:top}
th{background:#f1f5f9}iframe{width:100%;height:640px;border:1px solid #cbd5e1}
figure{margin:1rem 0}figcaption{font-weight:600}
@media print{iframe{display:none}h2{break-after:avoid}table{break-inside:avoid}}
"""


def page(title: str, sections: list[Section], stamp: str) -> str:
    esc = html.escape
    out = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width,initial-scale=1">',
           f"<title>{esc(title)}</title><style>{_CSS}</style></head><body>",
           f"<h1>{esc(title)}</h1><p>{esc(stamp)}</p>",
           '<p><a href="blueprint.pdf">Printable PDF</a></p>']  # fmt: skip
    for section in sections:
        out.append(f"<h2>{esc(section.title)}</h2>")
        for kind, value in section.blocks:
            if kind == "p":
                out.append(f"<p>{esc(value)}</p>")
            elif kind == "ul":
                out.append("<ul>" + "".join(f"<li>{esc(i)}</li>" for i in value) + "</ul>")
            elif kind == "table":
                head, rows = value
                out.append("<table><thead><tr>" + "".join(f"<th>{esc(h)}</th>" for h in head)
                           + "</tr></thead><tbody>"
                           + "".join("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in row) + "</tr>"
                                     for row in rows) + "</tbody></table>")  # fmt: skip
            elif kind == "diagram":
                src = "diagrams/" + value.file.replace(".json", ".html")
                out.append(f'<figure><figcaption><a href="{esc(src)}">{esc(value.title)}</a>'
                           f'</figcaption><iframe src="{esc(src)}" title="{esc(value.title)}"'
                           ' loading="lazy"></iframe></figure>')  # fmt: skip
    out.append("</body></html>")
    return "\n".join(out) + "\n"
