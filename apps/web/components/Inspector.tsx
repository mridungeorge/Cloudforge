"use client";

import { useState } from "react";
import type { FieldSpec, Kind, Op } from "@/lib/api";
import { connectOp, INTERNET } from "@/lib/graph";
import type { CloudForgeIR, Edge, IrNode } from "@/lib/ir";

interface Props {
  ir: CloudForgeIR;
  kinds: Map<string, Kind>;
  node: IrNode | null;
  edge: Edge | null;
  onOps: (ops: Op[]) => void;
}

function Field({
  name,
  spec,
  value,
  onCommit,
}: {
  name: string;
  spec: FieldSpec;
  value: unknown;
  onCommit: (value: string | number | boolean | null) => void;
}) {
  const current = value ?? spec.default;
  const id = `field-${name}`;
  const label = (
    <label htmlFor={id} className="text-xs text-slate-600">
      {name.replaceAll("_", " ")}
      {value === undefined && " (default)"}
    </label>
  );
  if (spec.type === "boolean") {
    return (
      <div className="flex items-center gap-2">
        <input
          id={id}
          type="checkbox"
          checked={current as boolean}
          onChange={(e) => onCommit(e.target.checked)}
        />
        {label}
      </div>
    );
  }
  if (spec.enum) {
    return (
      <div>
        {label}
        <select
          id={id}
          className="field"
          value={String(current)}
          onChange={(e) => onCommit(e.target.value)}
        >
          {spec.enum.map((option) => (
            <option key={option}>{option}</option>
          ))}
        </select>
      </div>
    );
  }
  const numeric = spec.type === "integer" || spec.type === "number";
  return (
    <div>
      {label}
      <input
        id={id}
        key={String(current)}
        className="field"
        type={numeric ? "number" : "text"}
        min={spec.min ?? undefined}
        max={spec.max ?? undefined}
        step={spec.type === "integer" ? 1 : "any"}
        defaultValue={String(current)}
        onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
        onBlur={(e) => {
          const text = e.target.value.trim();
          if (text === String(current)) return;
          onCommit(text === "" ? null : numeric ? Number(text) : text);
        }}
      />
    </div>
  );
}

function NodePanel({ ir, kinds, node, onOps }: Omit<Props, "edge" | "node"> & { node: IrNode }) {
  const [target, setTarget] = useState("");
  const kind = kinds.get(node.kind);
  const others = (ir.nodes ?? []).filter((n) => n.id !== node.id);
  const parents = others.filter((n) => kind?.allowed_parents.includes(n.kind));
  const targets = others.filter((n) => kind?.connects_to.includes(n.kind));
  const publicSource = kind?.accepts_public;
  const update = (patch: Record<string, unknown>) =>
    onOps([{ op: "update_node", id: node.id, ...patch }]);

  const section = (title: string, specs: Record<string, FieldSpec>, key: "props" | "usage") =>
    Object.keys(specs).length > 0 && (
      <fieldset className="space-y-2">
        <legend className="text-sm font-semibold">{title}</legend>
        {Object.entries(specs).map(([name, spec]) => (
          <Field
            key={`${node.id}-${name}`}
            name={name}
            spec={spec}
            value={node[key]?.[name]}
            onCommit={(value) => update({ [key]: { [name]: value } })}
          />
        ))}
      </fieldset>
    );

  return (
    <div className="space-y-4">
      <div>
        <h2 className="font-semibold">{kind?.title ?? node.kind}</h2>
        <p className="text-xs text-slate-500">id: {node.id}</p>
      </div>
      <div>
        <label htmlFor="node-name" className="text-xs text-slate-600">
          Name
        </label>
        <input
          id="node-name"
          key={`${node.id}-${node.name}`}
          className="field"
          defaultValue={node.name}
          maxLength={200}
          onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
          onBlur={(e) => {
            const name = e.target.value.trim();
            if (name && name !== node.name) update({ name });
          }}
        />
      </div>
      {(parents.length > 0 || node.parent) && (
        <div>
          <label htmlFor="node-parent" className="text-xs text-slate-600">
            Inside
          </label>
          <select
            id="node-parent"
            className="field"
            value={node.parent ?? ""}
            onChange={(e) => update({ parent: e.target.value || null })}
          >
            {kind?.allow_root && <option value="">(top level)</option>}
            {parents.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </div>
      )}
      {section("Properties", kind?.props ?? {}, "props")}
      {section("Usage assumptions", kind?.usage ?? {}, "usage")}
      {(targets.length > 0 || publicSource) && (
        <fieldset className="space-y-2">
          <legend className="text-sm font-semibold">Connect</legend>
          <select
            aria-label="Connect to"
            className="field"
            value={target}
            onChange={(e) => setTarget(e.target.value)}
          >
            <option value="">Choose…</option>
            {publicSource && <option value={INTERNET}>From the internet</option>}
            {targets.map((t) => (
              <option key={t.id} value={t.id}>
                To {t.name}
              </option>
            ))}
          </select>
          <button
            className="btn"
            disabled={!target}
            onClick={() => {
              onOps([
                target === INTERNET
                  ? connectOp(INTERNET, node)
                  : connectOp(node.id, targets.find((t) => t.id === target)!),
              ]);
              setTarget("");
            }}
          >
            Connect
          </button>
        </fieldset>
      )}
      {kind?.notes && <p className="text-xs text-slate-600">{kind.notes}</p>}
      <button className="btn text-red-700" onClick={() => onOps([{ op: "remove_node", id: node.id }])}>
        Delete
      </button>
    </div>
  );
}

function EdgePanel({ edge, onOps }: { edge: Edge; onOps: Props["onOps"] }) {
  const send = (patch: Partial<Edge>) => onOps([{ op: "connect", ...edge, ...patch }]);
  return (
    <div className="space-y-3">
      <h2 className="font-semibold">
        {edge.from} → {edge.to}
      </h2>
      <label className="block text-xs text-slate-600">
        Protocol
        <select
          className="field"
          value={edge.protocol}
          onChange={(e) => send({ protocol: e.target.value as Edge["protocol"] })}
        >
          {["https", "http", "tcp", "udp", "grpc"].map((p) => (
            <option key={p}>{p}</option>
          ))}
        </select>
      </label>
      <label className="block text-xs text-slate-600">
        Port
        <input
          key={`port-${edge.port}`}
          className="field"
          type="number"
          min={1}
          max={65535}
          defaultValue={edge.port}
          onBlur={(e) => Number(e.target.value) !== edge.port && send({ port: Number(e.target.value) })}
        />
      </label>
      <label className="block text-xs text-slate-600">
        Exposure
        <select
          className="field"
          value={edge.exposure}
          onChange={(e) => send({ exposure: e.target.value as Edge["exposure"] })}
        >
          <option>private</option>
          <option>public</option>
        </select>
      </label>
      <label className="block text-xs text-slate-600">
        Data per month (GB)
        <input
          key={`data-${edge.data_gb_month}`}
          className="field"
          type="number"
          min={0}
          defaultValue={edge.data_gb_month ?? ""}
          onBlur={(e) => {
            const value = e.target.value === "" ? null : Number(e.target.value);
            if (value !== (edge.data_gb_month ?? null)) send({ data_gb_month: value });
          }}
        />
      </label>
      <button
        className="btn text-red-700"
        onClick={() => onOps([{ op: "disconnect", from: edge.from, to: edge.to }])}
      >
        Delete connection
      </button>
    </div>
  );
}

export function Inspector({ ir, kinds, node, edge, onOps }: Props) {
  return (
    <aside aria-label="Inspector" className="w-72 shrink-0 overflow-y-auto border-l bg-white p-3">
      {node ? (
        <NodePanel key={node.id} ir={ir} kinds={kinds} node={node} onOps={onOps} />
      ) : edge ? (
        <EdgePanel edge={edge} onOps={onOps} />
      ) : (
        <p className="text-sm text-slate-500">Select a component or connection.</p>
      )}
    </aside>
  );
}
