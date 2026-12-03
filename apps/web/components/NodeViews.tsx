"use client";

import { Handle, NodeResizer, Position, type NodeProps } from "@xyflow/react";
import type { CanvasNode } from "@/lib/graph";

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
      <span className="block truncate text-xs text-slate-500">{data.title}</span>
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
      className={`h-full w-full rounded border bg-white px-3 py-2 shadow-sm ${selected ? "border-blue-600" : "border-slate-400"} ${data.trace ? TRACE[data.trace] : ""}`}
      data-trace={data.trace}
    >
      <Label data={data} />
      <Handles />
    </div>
  );
}

function Container({ data, selected }: NodeProps<CanvasNode>) {
  return (
    <div
      className={`h-full w-full rounded border-2 border-dashed px-3 py-1 ${selected ? "border-blue-600" : "border-slate-300"} bg-slate-400/5`}
    >
      <NodeResizer isVisible={selected} minWidth={200} minHeight={100} />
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
