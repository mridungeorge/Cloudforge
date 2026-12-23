"""Tool schemas and their server-side execution.

Schemas are strict with every parameter required, so "no change" is an empty string or list.
Props travel as key/value strings and are typed here against the kind's catalog entry.
"""

import json
import logging
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, cast

from jsonschema import Draft202012Validator
from pydantic import ValidationError

from cloudforge.agent.patterns import PatternError, load_patterns, pattern_ops
from cloudforge.availability.engine import Availability
from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.models import PROVIDER_SERVICE
from cloudforge.catalog.services import load_needs, load_supported
from cloudforge.engines_api import CLOUDS as PRICED
from cloudforge.engines_api import NO_PRICES, Cloud, price_book
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.ops import Op, OpError, OpList, apply_ops
from cloudforge.options import compare as compare_options
from cloudforge.pricing.engine import Estimate
from cloudforge.retrieval import search
from cloudforge.review.engine import Finding, Review, evaluate_design
from cloudforge.suggest import difference, measure, replace_node, suggest

log = logging.getLogger(__name__)

CLOUDS = ["aws", "azure", "gcp"]
REQUIREMENT_KEYS = (
    "workload_type (web|web_api|batch|data_pipeline|internal_tool), users_peak_concurrent, "
    "requests_per_second_peak, data_size_gb, availability_target_pct, rto_minutes, rpo_minutes, "
    "data_classification (public|internal|confidential|restricted), compliance (JSON list of "
    "privacy_act_au|essential_eight|ism|iso_27001|soc_2|pci_dss), "
    "data_residency, budget_monthly_usd (null when no budget is fixed), "
    "team_ops_maturity (solo|small_team|platform_team), "
    "priorities (JSON list of "
    "availability_first|recovery_first|security_first|cost_first|performance_first|simplicity_first)"
)

_STRING = {"type": "string"}


def _object(**properties: Any) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _pairs(description: str) -> dict[str, Any]:
    return {
        "type": "array",
        "description": description,
        "items": _object(key=_STRING, value=_STRING),
    }


def _text(description: str) -> dict[str, Any]:
    return {"type": "string", "description": description}


def _tool(
    name: str,
    description: str,
    schema: dict[str, Any],
    examples: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    tool = {"name": name, "description": description, "strict": True, "input_schema": schema}
    if examples:
        tool["input_examples"] = examples
    return tool


def tool_definitions() -> list[dict[str, Any]]:
    """Fixed order and content: the whole list sits in the prompt cache."""
    cloud = _object(cloud={"type": "string", "enum": CLOUDS})
    return [
        _tool(
            "ir_set_requirements",
            "Record what the user needs. Use it as soon as an interview answer gives a "
            "requirement, before designing. Do not use it for region or zones. Returns the "
            f"full requirements. Keys: {REQUIREMENT_KEYS}.",
            _object(patch=_pairs("Requirement keys to set; the value 'null' clears one.")),
        ),
        _tool(
            "ir_set_placement",
            "Set where the design runs. Use it for primary_region, zones (1 to 3), dr_region "
            "and dr_strategy (backup_restore|pilot_light|warm_standby|active_active). Do not "
            "use it for requirements. Returns the full placement.",
            _object(patch=_pairs("Placement keys to set; the value 'null' clears one.")),
        ),
        _tool(
            "ir_add_node",
            "Add one component to the design. Use catalog_search first if unsure of the kind, "
            "its props or where it may sit. Do not use it to change an existing component. "
            "Returns the new node id.",
            _object(
                id=_text("Short snake_case id, or an empty string to generate one."),
                kind=_text("A catalog kind."),
                name=_text("Display name, at most 200 characters."),
                parent=_text("Id of the containing node, or an empty string for the top level."),
                props=_pairs("Props that differ from the catalog defaults."),
            ),
            [
                {
                    "id": "api",
                    "kind": "container_service",
                    "name": "API",
                    "parent": "app",
                    "props": [{"key": "min_instances", "value": "2"}],
                }
            ],
        ),
        _tool(
            "ir_update_node",
            "Change an existing component. Use it for names, containment, props and usage "
            "assumptions such as traffic or storage. Do not use it to change a node's kind; "
            "remove and add instead. Returns the node after the change.",
            _object(
                id=_text("The node to change."),
                name=_text("New name, or an empty string to keep it."),
                parent=_text("New parent id, 'none' for top level, or an empty string to keep."),
                props=_pairs("Props to set; the value 'null' restores the default."),
                usage=_pairs("Usage assumptions to set; the value 'null' restores the default."),
            ),
        ),
        _tool(
            "ir_remove_node",
            "Remove a component, everything inside it and its connections. Use it when a "
            "component is not needed. Do not use it to move a node; use ir_update_node. "
            "Returns the ids removed.",
            _object(id=_text("The node to remove.")),
        ),
        _tool(
            "ir_connect",
            "Connect two components, replacing any connection between them. Use 'internet' as "
            "the source for traffic from public clients, which must be public exposure. Do not "
            "use it for containment. Returns the connection, or why the catalog forbids it.",
            _object(
                source=_text("Calling node id, or 'internet'."),
                target=_text("Called node id."),
                protocol={"type": "string", "enum": ["https", "http", "tcp", "udp", "grpc"]},
                port={
                    "type": "integer",
                    "description": "1 to 65535; 443 when the link has no port of its own.",
                },
                exposure={"type": "string", "enum": ["public", "private"]},
                data_gb_month={
                    "type": "number",
                    "description": "Monthly data over this link in GB, or 0 if unknown.",
                },
            ),
            [
                {
                    "source": "alb",
                    "target": "api",
                    "protocol": "https",
                    "port": 443,
                    "exposure": "private",
                    "data_gb_month": 50,
                }
            ],
        ),
        _tool(
            "ir_disconnect",
            "Remove one connection. Use it when two components should no longer talk. Do not "
            "use it before ir_connect, which already replaces. Returns confirmation.",
            _object(source=_STRING, target=_STRING),
        ),
        _tool(
            "ir_record_decision",
            "Record a design decision with its reason. Use it for each significant choice, each "
            "default you assumed and anything outside the catalog (choice 'open'). Do not record "
            "trivial settings. Returns the decision id.",
            _object(
                topic=_text("What was decided, at most 200 characters."),
                choice=_text("The option chosen, at most 200 characters."),
                why=_text("The reason, at most 2000 characters."),
                alternatives={
                    "type": "array",
                    "items": _STRING,
                    "description": "Options not chosen, each at most 200 characters.",
                },
            ),
        ),
        _tool(
            "ir_apply_pattern",
            "Add a reference pattern as a starting design. Use it when a pattern fits the "
            "workload, then adjust nodes. Do not apply a pattern the design already has. "
            "Patterns: three_tier_web, serverless_api, container_platform, event_pipeline, "
            "data_lake, static_site, hub_and_spoke. Returns the node ids added.",
            _object(
                pattern_id=_STRING,
                params=_pairs(
                    "Usually empty. Prop overrides as node_id.prop, for example dns.domain."
                ),
            ),
            [{"pattern_id": "static_site", "params": [{"key": "dns.domain", "value": "x.com"}]}],
        ),
        _tool(
            "engine_get_review",
            "Run the review rules on the current design. Use it after every design change and "
            "before calling a design ready. It does not change anything. Returns counts and the "
            "findings, most severe first.",
            _object(),
        ),
        _tool(
            "engine_get_cost",
            "Get the monthly list-price estimate for one cloud. Use it after design changes and "
            "whenever the user asks about money; never state a price from memory. It does not "
            "change anything. Returns totals, the largest lines and anything unpriced.",
            cloud,
        ),
        _tool(
            "engine_get_availability",
            "Get composite availability, recovery checks and the cheapest improvement for one "
            "cloud. Use it after design changes; never state an SLA from memory. It does not "
            "change anything. Returns the figures with whether the targets are met.",
            cloud,
        ),
        _tool(
            "engine_compare_clouds",
            "Compare cost, availability and findings across clouds. Use it when the user asks "
            "which cloud to choose. It does not change anything. Returns one summary per cloud, "
            "marking clouds that are not yet supported.",
            _object(),
        ),
        _tool(
            "ir_set_environments",
            "Set the extra environments built beside the design's own one, such as dev or "
            "staging, and whether each gets its own cloud account. Use it when the user asks for "
            "environments or a landing zone. It replaces the whole list. Returns what is set.",
            _object(
                environments={
                    "type": "array",
                    "description": "At most 4. Small means one copy of each part, no standby.",
                    "items": _object(
                        id=_text("2 to 10 lowercase letters or digits, such as 'dev'."),
                        size={"type": "string", "enum": ["same", "small"]},
                    ),
                },
                own_accounts={
                    "type": "boolean",
                    "description": "True to add a landing zone with one account for each.",
                },
            ),
        ),
        _tool(
            "engine_suggest",
            "Get measured improvements for this design and other services worth a look. Use it "
            "when the user asks for suggestions, what is wrong or what to improve. It does not "
            "change anything. Returns each change with its gains, trade-offs and before and "
            "after figures.",
            cloud,
        ),
        _tool(
            "engine_try_change",
            "Try one change on a copy and measure it. Use it for every 'why not', 'should I' and "
            "'what if' question about a part, before you answer. It does not change the design. "
            "Returns the figures before and after, or why the design refuses the change.",
            _object(
                cloud={"type": "string", "enum": CLOUDS},
                id=_text("The node the question is about."),
                action={"type": "string", "enum": ["replace_kind", "set_props", "remove"]},
                kind=_text("The new kind for replace_kind, otherwise an empty string."),
                props=_pairs("Props to try, or an empty list."),
            ),
            [
                {
                    "cloud": "aws",
                    "id": "web",
                    "action": "replace_kind",
                    "kind": "container_service",
                    "props": [],
                }
            ],
        ),
        _tool(
            "engine_compare_options",
            "Compare this design with itself taken three ways: lowest cost, staying up through "
            "failures and simplest to run. Use it when the user wants choices. It does not change "
            "anything. Returns figures and changes for each.",
            cloud,
        ),
        _tool(
            "catalog_search",
            "Find component kinds and reference patterns. Use it before adding a kind you have "
            "not used in this conversation. It is the only source of what can be designed. "
            "Returns matching kinds with props, placement rules and allowed connections.",
            _object(query=_text("Words describing the need, such as 'postgres database'.")),
        ),
    ]


_SCHEMAS = {t["name"]: Draft202012Validator(t["input_schema"]) for t in tool_definitions()}


@dataclass
class ToolResult:
    content: str
    is_error: bool = False


class ToolError(Exception):
    pass


def _value(raw: str) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def _known(given: Iterable[str], allowed: Iterable[str], what: str) -> None:
    """Name the settings that exist, so a wrong guess is corrected in one step."""
    allowed = list(allowed)
    if wrong := [key for key in given if key not in allowed]:
        raise ToolError(
            f"{what} has no setting {', '.join(wrong)}. Its settings: "
            f"{', '.join(allowed) or 'none'}"
        )


def _typed(pairs: list[dict[str, str]], specs: Mapping[str, Any]) -> dict[str, Any]:
    """Keep string fields as written; parse everything else."""
    _known([p["key"] for p in pairs], specs, "this component")
    out = {}
    for pair in pairs:
        key, raw = pair["key"], pair["value"]
        spec = specs.get(key)
        keep = spec is not None and spec.type in ("string", "cidr") and raw != "null"
        out[key] = raw if keep else _value(raw)
    return out


_MAY_BE_EMPTY = ("props", "usage", "params", "alternatives")


def _repaired(value: Any, schema: Mapping[str, Any]) -> Any:
    """Undo slips that have one meaning: a list or object sent as JSON text, a number, list or
    null sent where text is expected, and a left-out field whose empty value means "no change" or
    "none". Anything else is left for the schema to reject."""
    kind = schema.get("type")
    if kind in ("array", "object") and isinstance(value, str):
        parsed = _value(value)
        if isinstance(parsed, str):  # "value": "["a"]", a list quoted without escapes
            parsed = _value(value.replace('"[', "[").replace(']"', "]"))
        value = parsed if isinstance(parsed, list | dict) else value
    if kind == "string":
        return value.strip() if isinstance(value, str) else json.dumps(value)
    if kind == "array" and isinstance(value, list):
        return [_repaired(v, schema.get("items", {})) for v in value]
    if kind == "object" and isinstance(value, dict):
        known = schema.get("properties", {})
        blank: dict[str, Any] = {k: [] for k in _MAY_BE_EMPTY if k in known}
        blank |= {k: "" for k, s in known.items() if "empty string" in s.get("description", "")}
        return blank | {k: _repaired(v, known.get(k, {})) for k, v in value.items()}
    return value


class ToolRunner:
    """Checks a tool call against its schema, runs ``_<name>`` and reports errors as results."""

    schemas: Mapping[str, Draft202012Validator] = {}
    ir: Any
    catalog: Any
    requirement_keys = ""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.calls_valid: list[bool] = []
        self.call_errors: list[str] = []
        self.target_set = False
        self.began_with: set[str] = set()  # node ids at the start of the turn

    def _check_empty(self) -> None:
        """A pattern is a starting point: laid over parts added in this turn it doubles them."""
        if any(n.id not in self.began_with for n in self.ir.nodes):
            raise ToolError(
                "you already added components in this turn, so a pattern would double them. Go on "
                "with ir_add_node and ir_update_node, or remove those components first"
            )

    def _check_requirements(self, patch: dict[str, Any]) -> None:
        """Refuse unknown keys, and refuse to lower a target set earlier in the same turn: the
        design has to change to meet the target, never the target to match the design."""
        needs = self.ir.requirements
        _known(patch, type(needs).model_fields, "requirements")
        for key, value in patch.items():  # "a, b" or "['a']" for a list
            if isinstance(value, str) and isinstance(getattr(needs, key), list):
                patch[key] = re.findall(r"[\w-]+", value)
        if "availability_target_pct" not in patch:
            return
        new, old = patch["availability_target_pct"], needs.availability_target_pct
        lower = not isinstance(new, int | float) or (old and Decimal(str(new)) < Decimal(str(old)))
        if self.target_set and old is not None and lower:
            raise ToolError(
                f"the availability target stays at {old}: it is the user's requirement. "
                "Change the design, or tell the user the target is not met"
            )
        self.target_set = self.target_set or new is not None

    def _card(self, e: Any) -> dict[str, Any]:
        raise NotImplementedError

    def _help(self, name: str, given: dict[str, Any]) -> dict[str, Any]:
        """The facts that correct a refused call, so the model does not guess again."""
        kinds = {n.id: n.kind for n in self.ir.nodes}
        if name == "ir_set_requirements":
            return {"keys": self.requirement_keys}
        if name in ("ir_add_node", "ir_update_node"):
            entry = self.catalog.kinds.get(given.get("kind") or kinds.get(given["id"], ""))
            return {"component": self._card(entry)} if entry else {}
        if name == "ir_connect" and (entry := self.catalog.kinds.get(kinds.get(given["source"]))):
            return {"source_connects_to": entry.connects_to}
        return {}

    def run(self, name: str, tool_input: Any) -> ToolResult:
        self.calls.append(name)
        try:
            schema = self.schemas.get(name)
            if schema is None:
                raise ToolError(f"there is no tool '{name}'")
            tool_input = _repaired(tool_input, cast(dict[str, Any], schema.schema))
            problems = [e.message for e in schema.iter_errors(tool_input)]
            if problems:
                raise ToolError(f"input does not match the tool schema: {'; '.join(problems[:3])}")
        except ToolError as error:
            self.calls_valid.append(False)
            self.call_errors.append(f"{name}: {error}")
            return ToolResult(json.dumps({"error": str(error)}), is_error=True)
        self.calls_valid.append(True)
        handler: Callable[[dict[str, Any]], dict[str, Any]] = getattr(self, f"_{name}")
        try:
            return ToolResult(json.dumps(handler(tool_input), default=str, separators=(",", ":")))
        except (OpError, PatternError) as error:
            message = "; ".join(i.message for i in error.issues)
        except ToolError as error:
            message = str(error)
        except ValidationError as error:
            # Limits the schema states only in words, such as text lengths.
            message = "; ".join(f"{e['loc'][-1]}: {e['msg']}" for e in error.errors())
        except Exception:
            # A bug must not end the turn: its model calls would go uncharged. The details stay
            # in the log; the model hears only that the call failed.
            log.exception("tool %s failed", name)
            message = "the tool failed; try another way"
        return ToolResult(
            json.dumps(
                {"error": message, "fix": "correct the input and call again"}
                | self._help(name, tool_input)
            ),
            is_error=True,
        )


def _line(finding: Finding) -> str:
    return f"{finding.severity}: {finding.title}. {finding.detail}"


class Workspace(ToolRunner):
    """The design as the agent sees it during one turn, with the operations it has made."""

    schemas = _SCHEMAS
    requirement_keys = REQUIREMENT_KEYS
    ir: ArchitectureIR

    def __init__(self, ir: ArchitectureIR, catalog: Catalog) -> None:
        super().__init__()
        self.ir = ir
        self.began_with = {n.id for n in ir.nodes}
        self.catalog = catalog
        self.ops: list[Op] = []

    def _apply(self, ops: list[Op]) -> None:
        self.ir = apply_ops(self.ir, ops, self.catalog)
        self.ops += ops

    def _op(self, **op: Any) -> None:
        self._apply(OpList.validate_python([op]) if op else [])

    def _kind(self, node_id: str) -> str:
        node = next((n for n in self.ir.nodes if n.id == node_id), None)
        if node is None:
            raise ToolError(f"there is no node '{node_id}'")
        return node.kind

    def _specs(self, kind: str, part: str) -> Mapping[str, Any]:
        entry = self.catalog.kinds.get(kind)
        return getattr(entry, part) if entry else {}

    # -- edits

    def _ir_set_requirements(self, given: dict[str, Any]) -> dict[str, Any]:
        patch = {p["key"]: _value(p["value"]) for p in given["patch"]}
        self._check_requirements(patch)
        self._op(op="set_requirements", patch=patch)
        return {"requirements": self.ir.requirements.model_dump(mode="json", exclude_none=True)}

    def _ir_set_placement(self, given: dict[str, Any]) -> dict[str, Any]:
        patch = {p["key"]: _value(p["value"]) for p in given["patch"]}
        self._op(op="set_placement", patch=patch)
        return {"placement": self.ir.placement.model_dump(mode="json")}

    def _ir_add_node(self, given: dict[str, Any]) -> dict[str, Any]:
        before = {n.id for n in self.ir.nodes}
        self._op(
            op="add_node",
            id=given["id"] or None,
            kind=given["kind"],
            name=given["name"],
            parent=None if given["parent"] in ("", "none", "top level") else given["parent"],
            props=_typed(given["props"], self._specs(given["kind"], "props")),
        )
        return {"added": next(n.id for n in self.ir.nodes if n.id not in before)}

    def _ir_update_node(self, given: dict[str, Any]) -> dict[str, Any]:
        node_id = given["id"]
        kind = self._kind(node_id)
        op: dict[str, Any] = {
            "op": "update_node",
            "id": node_id,
            "props": _typed(given["props"], self._specs(kind, "props")),
            "usage": _typed(given["usage"], self._specs(kind, "usage")),
        }
        if given["name"]:
            op["name"] = given["name"]
        if given["parent"]:
            op["parent"] = None if given["parent"] == "none" else given["parent"]
        self._op(**op)
        node = next(n for n in self.ir.nodes if n.id == node_id)
        return {"node": node.model_dump(mode="json", exclude={"overrides"})}

    def _ir_remove_node(self, given: dict[str, Any]) -> dict[str, Any]:
        before = {n.id for n in self.ir.nodes}
        self._op(op="remove_node", id=given["id"])
        return {"removed": sorted(before - {n.id for n in self.ir.nodes})}

    def _ir_connect(self, given: dict[str, Any]) -> dict[str, Any]:
        edge = {
            "op": "connect",
            "from": given["source"],
            "to": given["target"],
            "protocol": given["protocol"],
            "port": given["port"],
            "exposure": given["exposure"],
            "data_gb_month": given["data_gb_month"] or None,
        }
        self._op(**edge)
        return {"connected": [given["source"], given["target"]]}

    def _ir_disconnect(self, given: dict[str, Any]) -> dict[str, Any]:
        self._op(**{"op": "disconnect", "from": given["source"], "to": given["target"]})
        return {"disconnected": [given["source"], given["target"]]}

    def _ir_record_decision(self, given: dict[str, Any]) -> dict[str, Any]:
        self._op(op="record_decision", **given)
        return {"decision": self.ir.decisions[-1].id}

    def _ir_apply_pattern(self, given: dict[str, Any]) -> dict[str, Any]:
        params = {p["key"]: _value(p["value"]) for p in given["params"]}
        self._check_empty()
        before = {n.id for n in self.ir.nodes}
        self._apply(pattern_ops(self.ir, self.catalog, given["pattern_id"], params))
        return {"added": [n.id for n in self.ir.nodes if n.id not in before]}

    def _ir_set_environments(self, given: dict[str, Any]) -> dict[str, Any]:
        self._apply(
            OpList.validate_python(
                [
                    {"op": "set_environments", "environments": given["environments"]},
                    {"op": "set_landing_zone", "enabled": given["own_accounts"]},
                ]
            )
        )
        return {
            "environments": [e.model_dump() for e in self.ir.environments],
            "own_accounts": self.ir.landing_zone,
        }

    # -- advice (read only): every figure is the engines', on a copy of the design

    def _engine_suggest(self, given: dict[str, Any]) -> dict[str, Any]:
        cloud: Cloud = given["cloud"]
        found = suggest(self.ir, self.catalog, price_book(self.ir, self.catalog, cloud), cloud)
        body = found.model_dump(mode="json")
        return {
            "now": body["now"],
            "changes": [
                s.model_dump(include={"title", "node_id", "benefits", "trade_offs"})
                | difference(found.now, s.after, found.currency)
                for s in found.suggestions
            ],
            "other_services": [
                {k: i[k] for k in ("title", "benefit", "trade_off")}
                | {"services": [s["name"] for s in i["services"]]}
                | {"built_here": i["supported"]}
                for i in body["ideas"][:6]
            ],
            "other_services_note": (
                "One with built_here true can be added with Terraform. The others have no price, "
                "SLA figure or Terraform here yet. Say so."
            ),
        }

    def _engine_try_change(self, given: dict[str, Any]) -> dict[str, Any]:
        node_id, action = given["id"], given["action"]
        kind = self._kind(node_id)
        node = next(n for n in self.ir.nodes if n.id == node_id)
        if action == "replace_kind":
            entry = self.catalog.kinds.get(given["kind"])
            if entry is None or entry.kind == PROVIDER_SERVICE:
                raise ToolError(
                    f"'{given['kind']}' cannot be measured: it has no price or Terraform here. "
                    "Use catalog_search for what it does, and compare it in words"
                )
            # The size and load it has now, defaults included, or the two would not compare.
            had_props = self.catalog.resolve_props(kind, node.props)
            had_usage = self.catalog.resolve_usage(kind, node.usage)
            props = {k: v for k, v in had_props.items() if k in entry.props}
            usage = {k: v for k, v in had_usage.items() if k in entry.usage}
            props |= _typed(given["props"], entry.props)
            ops = replace_node(self.ir, node, entry.kind, props, usage)
        elif action == "set_props":
            props = _typed(given["props"], self._specs(kind, "props"))
            ops = [{"op": "update_node", "id": node_id, "props": props}]
        else:
            ops = [{"op": "remove_node", "id": node_id}]
        tried = apply_ops(self.ir, OpList.validate_python(ops), self.catalog)
        cloud: Cloud = given["cloud"]
        book = price_book(self.ir, self.catalog, cloud)
        before, currency, old = measure(self.ir, self.catalog, book, cloud)
        after, _, new = measure(tried, self.catalog, book, cloud)
        had, has = ({(f.rule_id, f.node_id): f for f in found} for found in (old, new))
        return difference(before, after, currency) | {
            "problems_it_solves": [_line(f) for k, f in had.items() if k not in has],
            "problems_it_causes": [_line(f) for k, f in has.items() if k not in had],
            "note": "Tried on a copy; the design is unchanged. Say the cost difference as given.",
        }

    def _engine_compare_options(self, given: dict[str, Any]) -> dict[str, Any]:
        cloud: Cloud = given["cloud"]
        book = price_book(self.ir, self.catalog, cloud)
        found = compare_options(self.ir, self.catalog, book, cloud)
        body = found.model_dump(mode="json")
        for option, made in zip(body["options"], found.options, strict=True):
            del option["ops"], option["figures"]
            option |= difference(found.now, made.figures, found.currency)
        return body

    # -- engines (read only)

    def evaluate(self, cloud: Cloud = "aws") -> tuple[Estimate | None, Availability, Review]:
        book = price_book(self.ir, self.catalog, cloud)
        return evaluate_design(self.ir, self.catalog, book, cloud)

    def _engine_get_review(self, given: dict[str, Any]) -> dict[str, Any]:
        _, _, review = self.evaluate()
        return {
            "high": review.high,
            "medium": review.medium,
            "low": review.low,
            "findings": [
                f.model_dump(include={"rule_id", "severity", "node_id", "title", "detail"})
                for f in review.findings[:25]
            ],
            "not_shown": max(0, len(review.findings) - 25),
        }

    def _unsupported(self, cloud: str) -> dict[str, Any] | None:
        if cloud in PRICED:
            return None
        return {"cloud": cloud, "available": False, "reason": "no prices or SLA figures yet"}

    def _engine_get_cost(self, given: dict[str, Any]) -> dict[str, Any]:
        if missing := self._unsupported(given["cloud"]):
            return missing
        cost, _, _ = self.evaluate(given["cloud"])
        if cost is None:
            return {"available": False, "reason": NO_PRICES}
        priced = sorted(
            (line for line in cost.lines if line.on_demand is not None),
            key=lambda line: line.on_demand or 0,
            reverse=True,
        )
        return {
            "cloud": cost.cloud,
            "region": cost.region,
            "currency": cost.currency,
            "label": cost.label,
            "totals": cost.totals.model_dump(mode="json"),
            "complete": cost.complete,
            "unpriced": cost.unavailable,
            "largest_lines": [
                {"node": line.node_id, "label": line.label, "on_demand": str(line.on_demand)}
                for line in priced[:8]
            ],
        }

    def _engine_get_availability(self, given: dict[str, Any]) -> dict[str, Any]:
        if missing := self._unsupported(given["cloud"]):
            return missing
        _, result, _ = self.evaluate(given["cloud"])
        change = result.cheapest_change
        return {
            "cloud": given["cloud"],
            "target_pct": result.target_pct,
            "composite_pct": result.composite_pct,
            "meets_target": result.meets_target,
            "downtime_minutes_month": result.downtime_minutes_month,
            "rto_met": result.rto_met,
            "recovery": [r.model_dump(mode="json") for r in result.recovery],
            "single_points_of_failure": result.model_dump(mode="json")["single_points_of_failure"],
            "cheapest_change": change.model_dump(mode="json", exclude={"ops"}) if change else None,
            "paths_missing_target": [
                {
                    "nodes": p.nodes,
                    "composite_pct": p.composite_pct,
                    "weakest": p.weakest,
                    "cheapest_change": p.cheapest_change.model_dump(mode="json", exclude={"ops"})
                    if p.cheapest_change
                    else None,
                }
                for p in result.paths
                if p.meets_target is False
            ],
            "caveat": result.caveat,
        }

    def _engine_compare_clouds(self, given: dict[str, Any]) -> dict[str, Any]:
        compared: dict[str, Any] = {}
        for cloud in PRICED:
            cost = self._engine_get_cost({"cloud": cloud})
            availability = self._engine_get_availability({"cloud": cloud})
            _, _, review = self.evaluate(cloud)
            compared[cloud] = {
                "available": True,
                "monthly": cost.get("totals"),
                "currency": cost.get("currency"),
                "composite_pct": availability["composite_pct"],
                "findings": {"high": review.high, "medium": review.medium, "low": review.low},
            }
            if "reason" in cost:  # figures for availability, none for cost
                compared[cloud]["no_prices"] = cost["reason"]
        return compared

    # -- catalog

    def _card(self, e: Any) -> dict[str, Any]:
        """What the model needs to know to place, set and connect one kind."""
        return {
            "kind": e.kind,
            "title": e.title,
            "aws_service": e.clouds.aws.service,
            "parent": [*e.allowed_parents, *(["top level"] if e.allow_root else [])],
            "connects_to": e.connects_to,
            "accepts_public": e.accepts_public,
            "props": {
                k: s.model_dump(exclude_none=True, exclude={"type"}) for k, s in e.props.items()
            },
            "usage": list(e.usage),
        }

    def _catalog_search(self, given: dict[str, Any]) -> dict[str, Any]:
        words = [w for w in re.findall(r"[a-z0-9]+", given["query"].lower()) if len(w) > 2]

        def score(*texts: str) -> int:
            haystack = " ".join(texts).lower().replace("_", " ")
            return sum(w in haystack for w in words)

        kinds = []
        for entry in self.catalog.kinds.values():
            props = " ".join(
                [*entry.props, *(v for s in entry.props.values() for v in (s.enum or []))]
            )
            services = " ".join(getattr(entry.clouds, c).service for c in CLOUDS)
            hits = 2 * score(entry.kind, entry.title) + score(services, props, entry.group)
            if hits:
                kinds.append((hits, entry))
        kinds.sort(key=lambda item: (-item[0], item[1].kind))
        patterns = [
            p for p in load_patterns(self.catalog.root).values() if score(p.id, p.title, p.summary)
        ]
        result: dict[str, Any] = {
            "kinds": [self._card(e) for _, e in kinds[:6]],
            "patterns": [
                {
                    "id": p.id,
                    "summary": p.summary,
                    "use_when": p.use_when,
                    "avoid_when": p.avoid_when,
                }
                for p in patterns[:3]
            ],
        }
        others = [
            (3 * score(s.name, *s.aliases) + score(s.summary), cloud, s)
            for cloud in CLOUDS
            for s in self.catalog.services[cloud].services
            if not s.hidden
            and s.id not in load_supported(self.catalog.root)[cloud]
            and score(s.name, *s.aliases, s.summary)
        ]
        others.sort(key=lambda item: (-item[0], item[1], item[2].name))
        if others:
            result["other_services"] = [
                {"cloud": cloud, "id": s.id, "name": s.name, "what": s.summary}
                for _, cloud, s in others[:8]
            ]
            result["other_services_note"] = (
                "Add one as kind provider_service with props {cloud: id}. CloudForge has no price, "
                "SLA figure or Terraform for it, so say that and prefer a kind above when it fits."
            )
        needs = sorted(
            ((score(n.title, n.what), n) for n in load_needs(self.catalog.root)),
            key=lambda item: -item[0],
        )
        if met := [n for hits, n in needs if hits][:3]:
            result["needs"] = [
                n.model_dump(include={"title", "what", "aws", "azure", "gcp"}) for n in met
            ]
        passages = search(self.catalog, given["query"], limit=4)
        result["passages"] = [
            {"ref": p.ref, "title": p.title, "text": p.text, "links": list(p.links)}
            for p in passages
        ]
        if not kinds and not patterns and not passages:
            result["note"] = "nothing matches; record it as an open decision"
        return result
