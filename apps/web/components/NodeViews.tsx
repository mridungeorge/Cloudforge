"use client";

import { Handle, NodeResizer, Position, type NodeProps } from "@xyflow/react";
import type { CanvasNode } from "@/lib/graph";
import { ACTION_WORDS } from "@/lib/plan";

function Handles() {
  return (
    <>
      <Handle type="target" position={Position.Left} style={{ width: 10, height: 10 }} />
      <Handle type="source" position={Position.Right} style={{ width: 10, height: 10 }} />
    </>
  );
}

function Label({ data }: { data: CanvasNode["data"] }) {
  return (
    <>
      <span className="block truncate text-sm font-medium">{data.name}</span>
      <span className="block truncate text-xs text-slate-500">
        {data.unsupported && data.title === data.name ? "Not priced or exported yet" : data.title}
      </span>
      {(data.planned || data.drifted) && (
        <span
          className={`absolute -top-3 right-1 rounded px-1.5 text-[11px] font-medium text-white ${
            data.planned === "delete" || data.planned === "replace" ? "bg-red-700" : data.planned === "create" ? "bg-emerald-800" : "bg-slate-800"
          }`}
          data-testid="plan-tag"
        >
          {data.planned ? ACTION_WORDS[data.planned] : "changed by hand"}
          {data.planned && data.drifted ? ", changed by hand" : ""}
        </span>
      )}
    </>
  );
}

const TRACE = {
  on: "ring-4 ring-emerald-400",
  failed: "ring-4 ring-red-500 opacity-70",
};

function Resource({ data, selected }: NodeProps<CanvasNode>) {
  return (
    <div
      className={`relative h-full w-full rounded border bg-white px-3 py-2 shadow-sm ${data.unsupported ? "border-dashed" : ""} ${selected ? "border-blue-600" : "border-slate-400"} ${data.trace ? TRACE[data.trace] : ""}`}
      data-trace={data.trace}
    >
      <Label data={data} />
      <Handles />
    </div>
  );
}

// Zone groups: every subnet tier spans every zone, so zones are lanes across the network rather
// than containers a node can be dropped into (DECISIONS.md).
function Zones({ count }: { count: number }) {
  const zones = Array.from({ length: Math.max(1, Math.min(count, 6)) }, (_, i) => i);
  return (
    <div
      aria-label={`${zones.length} availability ${zones.length === 1 ? "zone" : "zones"}`}
      className="pointer-events-none absolute inset-x-2 bottom-2 top-12 flex gap-1"
      data-testid="zone-lanes"
    >
      {zones.map((i) => (
        <div key={i} className="flex-1 rounded border border-dashed border-sky-300 bg-sky-50/40">
          <span className="block px-1 text-[11px] text-sky-800">Zone {String.fromCharCode(97 + i)}</span>
        </div>
      ))}
    </div>
  );
}

function Container({ data, selected }: NodeProps<CanvasNode>) {
  return (
    <div
      className={`relative h-full w-full rounded border-2 border-dashed px-3 py-1 ${selected ? "border-blue-600" : "border-slate-300"} bg-slate-400/5`}
    >
      <NodeResizer isVisible={selected} minWidth={200} minHeight={100} />
      {data.zones !== undefined && <Zones count={data.zones} />}
      <Label data={data} />
    </div>
  );
}

function Internet() {
  return (
    <div className="rounded-full border border-slate-500 bg-slate-800 px-5 py-2 text-sm text-white">
      Internet
      <Handle type="source" position={Position.Right} style={{ width: 10, height: 10 }} />
    </div>
  );
}

export const nodeTypes = { resource: Resource, container: Container, internet: Internet };
