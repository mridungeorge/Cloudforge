"use client";

import type { Op } from "@/lib/api";
import type { AiIR, AiKind, AiNode, Evaluation } from "@/lib/ai";
import { connectAiOp, money } from "@/lib/ai";
import { Field } from "../Inspector";

// The selected component: its settings and stated usage from the catalog, what it joins, and the
// figures and findings that are about it.
export function AiInspector({
  ir,
  node,
  kinds,
  evaluation,
  onOps,
}: {
  ir: AiIR;
  node: AiNode | null;
  kinds: Map<string, AiKind>;
  evaluation: Evaluation | null;
  onOps: (ops: Op[]) => void;
}) {
  if (!node) {
    return (
      <p className="text-slate-500">
        Select a component on the canvas to change its settings, or add one from the palette.
      </p>
    );
  }
  const kind = kinds.get(node.kind);
  const targets = ir.nodes.filter(
    (n) => n.id !== node.id && kind?.connects_to.includes(n.kind),
  );
  const lines = evaluation?.cost.lines.filter((l) => l.node_id === node.id) ?? [];
  const findings = evaluation?.review.findings.filter((f) => f.node_id === node.id) ?? [];
  const section = (title: string, key: "props" | "usage") => {
    const specs = kind?.[key] ?? {};
    if (Object.keys(specs).length === 0) return null;
    return (
      <fieldset className="space-y-2">
        <legend className="mb-1 font-medium">{title}</legend>
        {Object.entries(specs).map(([name, spec]) => (
          <Field
            key={`${node.id}-${name}`}
            name={name}
            spec={spec}
            value={node[key][name]}
            onCommit={(value) => onOps([{ op: "update_node", id: node.id, [key]: { [name]: value } }])}
          />
        ))}
      </fieldset>
    );
  };

  return (
    <>
      <div>
        <h2 className="font-semibold">{node.name}</h2>
        <p className="text-xs text-slate-500">
          {kind?.title}. {kind?.summary}
        </p>
      </div>
      <label className="block">
        <span className="text-xs text-slate-600">Name</span>
        <input
          key={node.name}
          className="field"
          defaultValue={node.name}
          maxLength={200}
          onBlur={(e) => {
            const name = e.target.value.trim();
            if (name && name !== node.name) onOps([{ op: "update_node", id: node.id, name }]);
          }}
        />
      </label>
      {section("Settings", "props")}
      {section("Usage", "usage")}
      {targets.length > 0 && (
        <label className="block">
          <span className="text-xs text-slate-600">Connect to</span>
          <select
            className="field"
            value=""
            onChange={(e) => {
              const op = connectAiOp(ir, node.id, e.target.value);
              if (op) onOps([op]);
            }}
          >
            <option value="">Choose a component…</option>
            {targets.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>
        </label>
      )}
      {lines.length > 0 && (
        <ul className="space-y-1">
          {lines.map((l) => (
            <li key={l.label}>
              {l.label}: {money(l.monthly_usd)} a month
              {l.source_url && (
                <>
                  {" "}
                  <a className="underline" href={l.source_url} target="_blank" rel="noreferrer">
                    source
                  </a>
                </>
              )}
            </li>
          ))}
        </ul>
      )}
      {findings.map((f) => (
        <p key={f.rule_id}>
          <strong>{f.severity}</strong>: {f.title}. {f.detail}
        </p>
      ))}
      <button
        type="button"
        className="btn text-red-700"
        onClick={() => onOps([{ op: "remove_node", id: node.id }])}
      >
        Remove {node.name}
      </button>
    </>
  );
}
