"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { CLOUD_NAMES, request, type Cloud, type FieldSpec, type Kind, type Op, type ProviderServices } from "@/lib/api";
import { connectOp, INTERNET } from "@/lib/graph";
import type { CloudForgeIR, Edge, IrNode } from "@/lib/ir";
import { fieldLabel } from "@/lib/labels";
import { PROVIDER_SERVICE } from "@/lib/services";
import type { Evaluation } from "./Summary";

interface Props {
  ir: CloudForgeIR;
  kinds: Map<string, Kind>;
  node: IrNode | null;
  edge: Edge | null;
  onOps: (ops: Op[]) => void;
  evaluation?: Evaluation | null;
  cloud?: Cloud;
  services?: ProviderServices | null;
}

const TABS = ["Properties", "Usage", "Cost", "Availability", "Findings", "Code"] as const;
type Tab = (typeof TABS)[number];
const NO_FIGURES = "Figures appear once the summary bar has evaluated the design for this cloud.";

function Source({ url }: { url: string | null }) {
  return url ? (
    <a className="underline" href={url} target="_blank" rel="noreferrer">
      source
    </a>
  ) : null;
}

function CostTab({ node, evaluation }: { node: IrNode; evaluation: Evaluation | null }) {
  const cost = evaluation?.cost;
  if (!cost) return <p className="text-slate-500">{evaluation ? "No prices for this region." : NO_FIGURES}</p>;
  const lines = cost.lines.filter((l) => l.node_id === node.id);
  if (lines.length === 0) return <p className="text-slate-500">This component adds no priced line.</p>;
  return (
    <ul className="space-y-1">
      {lines.map((l) => (
        <li key={l.id}>
          {l.label}: {l.on_demand === null ? "no price" : `${cost.currency} ${l.on_demand} a month`}{" "}
          <Source url={l.source_url} />
        </li>
      ))}
    </ul>
  );
}

function AvailabilityTab({ node, evaluation }: { node: IrNode; evaluation: Evaluation | null }) {
  if (!evaluation) return <p className="text-slate-500">{NO_FIGURES}</p>;
  const a = evaluation.availability;
  const part = a.paths.flatMap((p) => p.components).find((c) => c.node_id === node.id);
  const spof = a.single_points_of_failure.find((s) => s.node_id === node.id);
  const recovery = a.recovery.find((r) => r.node_id === node.id);
  return (
    <div className="space-y-2">
      {part ? (
        <p>
          {part.availability_pct === null ? "No published SLA" : `SLA ${part.availability_pct}%`} as{" "}
          {part.configuration}. <Source url={part.source_url} />
        </p>
      ) : (
        <p className="text-slate-500">Not on a request path.</p>
      )}
      {spof && <p className="text-red-700">Single point of failure: {spof.reason}</p>}
      {recovery && (
        <p>
          Recovery: {recovery.mechanism}
          {recovery.rpo_minutes !== null && `, RPO ${recovery.rpo_minutes} minutes`}
          {recovery.rpo_met === false && " (not met)"}. <Source url={recovery.source_url} />
        </p>
      )}
      <p className="text-xs text-slate-500">SLA figures checked on {a.sla_checked_on}.</p>
    </div>
  );
}

function FindingsTab({
  node,
  evaluation,
  onOps,
}: {
  node: IrNode;
  evaluation: Evaluation | null;
  onOps: (ops: Op[]) => void;
}) {
  if (!evaluation) return <p className="text-slate-500">{NO_FIGURES}</p>;
  const found = evaluation.review.findings.filter((f) => f.node_id === node.id);
  if (found.length === 0) return <p className="text-slate-500">No findings for this component.</p>;
  return (
    <ul className="space-y-2">
      {found.map((f) => (
        <li key={f.rule_id}>
          <p>
            <span className="font-medium">[{f.severity}]</span> {f.title}
          </p>
          <p className="text-xs text-slate-600">{f.detail}</p>
          {f.controls && f.controls.length > 0 && (
            <p className="text-xs text-slate-500">
              Helps with: {f.controls.map((c) => `${c.control} (${c.title})`).join("; ")}
            </p>
          )}
          {f.fix && (
            <button className="btn mt-1" onClick={() => onOps(f.fix!)}>
              Apply fix
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}

interface Snippet {
  file: string;
  context: string;
  text: string;
}

function CodeTab({ ir, node, cloud }: { ir: CloudForgeIR; node: IrNode; cloud: Cloud }) {
  const [found, setFound] = useState<Snippet[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    setFound(null);
    setError("");
    const query = new URLSearchParams({ cloud, node: node.id });
    request<{ snippets: Snippet[] }>("POST", `/v1/engines/preview?${query}`, ir)
      .then((body) => body.snippets)
      .then(
        (snippets) => current && setFound(snippets),
        (e: Error) => current && setError(e.message),
      );
    return () => {
      current = false;
    };
  }, [ir, node.id, cloud]);
  if (error) return <p role="alert" className="text-red-700">{error}</p>;
  if (!found) return <p className="text-slate-500">…</p>;
  if (found.length === 0) return <p className="text-slate-500">No generated code names this component.</p>;
  return (
    <div className="space-y-2" data-testid="code-preview">
      <p className="text-xs text-slate-500">From the generators; the export validates every file.</p>
      {found.map((s, i) => (
        <figure key={i}>
          <figcaption className="text-xs text-slate-600">
            {s.file}
            {s.context && ` (${s.context})`}
          </figcaption>
          <pre className="overflow-x-auto rounded bg-slate-50 p-1 text-xs">{s.text}</pre>
        </figure>
      ))}
    </div>
  );
}

export function Field({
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
      {fieldLabel(name)}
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

/** Which real service a "cloud service" part is on each cloud, chosen from the provider's own list. */
function ServicePicker({
  node,
  services,
  onChoose,
}: {
  node: IrNode;
  services: ProviderServices | null;
  onChoose: (cloud: Cloud, id: string | null) => void;
}) {
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-semibold">Service on each cloud</legend>
      <p className="text-xs text-slate-500">
        CloudForge has no price, SLA figure or Terraform for these yet. The estimate is marked incomplete and the export
        lists what to create yourself.
      </p>
      {(Object.keys(CLOUD_NAMES) as Cloud[]).map((cloud) => {
        const chosen = String(node.props?.[cloud] ?? "");
        const list = (services?.[cloud] ?? []).filter((s) => !s.kind || s.id === chosen);
        const picked = list.find((s) => s.id === chosen);
        return (
          <div key={cloud}>
            <label htmlFor={`service-${cloud}`} className="text-xs text-slate-600">
              {CLOUD_NAMES[cloud]}
            </label>
            <select
              id={`service-${cloud}`}
              className="field"
              value={chosen}
              onChange={(e) => onChoose(cloud, e.target.value || null)}
            >
              <option value="">None chosen</option>
              {[...new Set(list.map((s) => s.category))].map((category) => (
                <optgroup key={category} label={category}>
                  {list
                    .filter((s) => s.category === category)
                    .map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                </optgroup>
              ))}
            </select>
            {picked?.summary && <p className="mt-1 text-xs text-slate-600">{picked.summary}</p>}
            {picked && (
              <a className="text-xs underline" href={picked.url} target="_blank" rel="noreferrer">
                {CLOUD_NAMES[cloud]} page
              </a>
            )}
          </div>
        );
      })}
    </fieldset>
  );
}

// Inputs below hold their own text until blur. A refused edit leaves the design unchanged, so a
// key built from the value alone would keep the refused text on screen. Every design the editor
// receives, including the one reloaded after a refusal, is a new object: numbering those objects
// and putting the number in the keys resets the inputs to what the server holds.
const stamps = new WeakMap<object, number>();
let lastStamp = 0;
function stampOf(design: object): number {
  let stamp = stamps.get(design);
  if (stamp === undefined) {
    stamp = ++lastStamp;
    stamps.set(design, stamp);
  }
  return stamp;
}

function NodePanel({
  ir,
  kinds,
  node,
  onOps,
  evaluation = null,
  cloud = "aws",
  services = null,
}: Omit<Props, "edge" | "node"> & { node: IrNode }) {
  const [target, setTarget] = useState("");
  const [tab, setTab] = useState<Tab>("Properties");
  const stamp = stampOf(ir);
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
            key={`${node.id}-${name}-${stamp}`}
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
      <div role="tablist" aria-label="Component details" className="flex flex-wrap gap-1">
        {TABS.map((t) => (
          <button
            key={t}
            role="tab"
            id={`inspector-tab-${t}`}
            aria-selected={tab === t}
            aria-controls="inspector-tabpanel"
            className={`rounded px-1.5 text-xs ${tab === t ? "bg-slate-800 text-white" : "bg-slate-100"}`}
            onClick={() => setTab(t)}
          >
            {t}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id="inspector-tabpanel"
        aria-labelledby={`inspector-tab-${tab}`}
        className="space-y-4 text-sm"
      >
        {tab === "Usage" && (section("Usage assumptions", kind?.usage ?? {}, "usage") || (
          <p className="text-slate-500">This kind has no usage assumptions.</p>
        ))}
        {tab === "Cost" && <CostTab node={node} evaluation={evaluation} />}
        {tab === "Availability" && <AvailabilityTab node={node} evaluation={evaluation} />}
        {tab === "Findings" && <FindingsTab node={node} evaluation={evaluation} onOps={onOps} />}
        {tab === "Code" && <CodeTab ir={ir} node={node} cloud={cloud} />}
        {tab === "Properties" && (
          <>
            {node.kind === "ai_model" && typeof node.props?.ai_design === "string" && node.props.ai_design && (
              <p>
                <Link className="underline" href={`/ai/${encodeURIComponent(node.props.ai_design)}`}>
                  Open the AI design
                </Link>{" "}
                for its prompts, checks and token costs.
              </p>
            )}
            <div>
              <label htmlFor="node-name" className="text-xs text-slate-600">
                Name
              </label>
              <input
                id="node-name"
                key={`${node.id}-${node.name}-${stamp}`}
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
            {node.kind === PROVIDER_SERVICE ? (
              <ServicePicker
                node={node}
                services={services}
                onChoose={(where, id) => update({ props: { [where]: id } })}
              />
            ) : (
              section("Properties", kind?.props ?? {}, "props")
            )}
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
          </>
        )}
      </div>
    </div>
  );
}

function EdgePanel({ edge, onOps, stamp }: { edge: Edge; onOps: Props["onOps"]; stamp: number }) {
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
          key={`port-${edge.port}-${stamp}`}
          className="field"
          type="number"
          min={1}
          max={65535}
          defaultValue={edge.port}
          onBlur={(e) => {
            const port = Number(e.target.value);
            // An empty or out-of-range port is not sent: the field goes back to the stored one.
            if (!Number.isInteger(port) || port < 1 || port > 65535) {
              e.target.value = String(edge.port);
              return;
            }
            if (port !== edge.port) send({ port });
          }}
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
          key={`data-${edge.data_gb_month}-${stamp}`}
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

export function Inspector({ ir, kinds, node, edge, onOps, evaluation, cloud, services = null }: Props) {
  return (
    <aside aria-label="Inspector" className="w-72 shrink-0 overflow-y-auto border-l bg-white p-3 max-md:w-full max-md:border-l-0">
      {node ? (
        <NodePanel
          key={node.id}
          ir={ir}
          kinds={kinds}
          node={node}
          onOps={onOps}
          evaluation={evaluation}
          cloud={cloud}
          services={services}
        />
      ) : edge ? (
        <EdgePanel edge={edge} onOps={onOps} stamp={stampOf(ir)} />
      ) : (
        <p className="text-sm text-slate-500">Select a component or connection.</p>
      )}
    </aside>
  );
}
