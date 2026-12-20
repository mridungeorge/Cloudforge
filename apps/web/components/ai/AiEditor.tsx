"use client";

import {
  applyNodeChanges,
  Background,
  Controls,
  Handle,
  Position,
  ReactFlow,
  ReactFlowProvider,
  type Connection,
  type NodeChange,
  type NodeProps,
} from "@xyflow/react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type Op } from "@/lib/api";
import {
  aiApi,
  COLUMNS,
  connectAiOp,
  LENS_NAMES,
  LENSES,
  money,
  toAiFlow,
  type AiCanvasNode,
  type AiKind,
  type AiState,
  type Evaluation,
  type Lens,
} from "@/lib/ai";
import { ChatPanel } from "../ChatPanel";
import { AiCompare } from "./AiCompare";
import { Budgets, Cost, Review } from "./AiFigures";
import { AiGuide } from "./AiGuide";
import { AiInspector } from "./AiInspector";
import { AiShip } from "./AiShip";
import { Tabs } from "./Tabs";

function AiNodeView({ data, selected }: NodeProps<AiCanvasNode>) {
  return (
    <div
      className={`w-48 rounded border bg-white px-3 py-2 shadow-sm ${selected ? "border-blue-600" : "border-slate-400"} ${data.failed ? "ring-4 ring-red-500" : ""}`}
    >
      <span className="block truncate text-sm font-medium">{data.name}</span>
      <span className="block truncate text-xs text-slate-500">{data.title}</span>
      {data.high > 0 && (
        <span className="mt-1 block text-xs font-semibold text-red-700">
          {data.high} high {data.high === 1 ? "finding" : "findings"}
        </span>
      )}
      <Handle type="target" position={Position.Left} style={{ width: 10, height: 10 }} />
      <Handle type="source" position={Position.Right} style={{ width: 10, height: 10 }} />
    </div>
  );
}
const nodeTypes = { ai: AiNodeView };

const TABS = [
  { id: "inspect", title: "Component" },
  { id: "review", title: "Review" },
  { id: "cost", title: "Cost" },
  { id: "budgets", title: "Budgets" },
  { id: "compare", title: "Compare" },
  { id: "guide", title: "Guide" },
  { id: "ship", title: "Export" },
];

function Canvas({ projectId }: { projectId: string }) {
  const [kinds, setKinds] = useState<Map<string, AiKind>>(new Map());
  const [state, setState] = useState<AiState | null>(null);
  const [evaluation, setEvaluation] = useState<Evaluation | null>(null);
  const [nodes, setNodes] = useState<AiCanvasNode[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [failed, setFailed] = useState<string[]>([]);
  const [lens, setLens] = useState<Lens>("direct");
  const [tab, setTab] = useState("inspect");
  const [chat, setChat] = useState(false);
  const [error, setError] = useState("");
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const latest = useRef<AiState | null>(null);

  const show = useCallback((next: AiState) => {
    latest.current = next;
    setState(next);
  }, []);
  // Edits run one at a time, each on the version the one before produced.
  const run = useCallback(
    (task: () => Promise<AiState | void>) => {
      queue.current = queue.current
        .then(async () => {
          setError("");
          const next = await task();
          if (next) show(next);
        })
        .catch(async (e: Error) => {
          setError(e.message);
          show(await aiApi.get(projectId));
        })
        .catch(() => {});
    },
    [projectId, show],
  );
  const edit = useCallback(
    (ops: Op[]) => run(() => aiApi.edit(projectId, latest.current!.version, ops)),
    [projectId, run],
  );

  useEffect(() => {
    aiApi.catalog().then((c) => setKinds(new Map(c.kinds.map((k) => [k.kind, k]))), () => {});
    aiApi.get(projectId).then(show, (e: Error) => setError(e.message));
  }, [projectId, show]);

  useEffect(() => {
    if (!state) return;
    aiApi.evaluate(state.ir, lens).then(setEvaluation, (e: Error) => {
      setEvaluation(null);
      setError(e.message);
    });
  }, [state, lens]);

  const graph = useMemo(
    () =>
      state
        ? toAiFlow(state.ir, state.layout, kinds, evaluation?.review.findings ?? [], failed)
        : { nodes: [], edges: [] },
    [state, kinds, evaluation, failed],
  );
  useEffect(() => setNodes(graph.nodes), [graph.nodes]);

  const onNodesChange = useCallback(
    (changes: NodeChange<AiCanvasNode>[]) => {
      setNodes((current) => applyNodeChanges(changes, current));
      for (const change of changes) {
        if (change.type === "position" && change.dragging === false && change.position) {
          const at = change.position;
          run(async () => {
            const current = latest.current!;
            await api.saveLayout(projectId, current.version, { [change.id]: at });
            return { ...current, layout: { ...current.layout, [change.id]: at } };
          });
        }
      }
    },
    [projectId, run],
  );
  const onConnect = useCallback(
    (c: Connection) => {
      const op = latest.current && connectAiOp(latest.current.ir, c.source, c.target);
      if (op) edit([op]);
    },
    [edit],
  );

  if (!state) {
    return <p className="p-8" role={error ? "alert" : "status"}>{error || "Loading the design…"}</p>;
  }
  const node = state.ir.nodes.find((n) => n.id === selected) ?? null;
  const grouped = COLUMNS.map((c) => ({
    ...c,
    kinds: [...kinds.values()].filter((k) => c.groups.includes(k.group)),
  }));

  return (
    <div className="flex h-screen flex-col">
      <header className="flex flex-wrap items-center gap-2 border-b bg-white px-3 py-2">
        <Link className="text-sm underline" href="/projects">
          Designs
        </Link>
        <h1 className="font-semibold">{state.name}</h1>
        <span className="text-xs text-slate-500">AI design, version {state.version}</span>
        <label className="ml-auto flex items-center gap-1 text-sm">
          Hosting
          <select className="field w-auto" value={lens} onChange={(e) => setLens(e.target.value as Lens)}>
            {LENSES.map((l) => (
              <option key={l} value={l}>
                {LENS_NAMES[l]}
              </option>
            ))}
          </select>
        </label>
        {evaluation && (
          <span className="text-sm" aria-live="polite">
            {money(evaluation.cost.monthly_usd)}/month{evaluation.cost.complete ? "" : " (incomplete)"} ·{" "}
            {evaluation.review.high} high
          </span>
        )}
        <button type="button" className="btn" disabled={!state.can_undo} onClick={() => run(() => aiApi.undo(projectId))}>
          Undo
        </button>
        <button type="button" className="btn" disabled={!state.can_redo} onClick={() => run(() => aiApi.redo(projectId))}>
          Redo
        </button>
        <button type="button" className="btn" aria-pressed={chat} onClick={() => setChat((c) => !c)}>
          Architect chat
        </button>
      </header>
      {error && (
        <p role="alert" className="border-b bg-red-50 px-3 py-1 text-sm text-red-700">
          {error}
        </p>
      )}
      <div className="flex min-h-0 flex-1">
        {chat && (
          <ChatPanel
            projectId={projectId}
            version={state.version}
            domain="ai"
            onChanged={() => run(() => aiApi.get(projectId))}
            onReject={() => run(() => aiApi.undo(projectId))}
          />
        )}
        <nav aria-label="Components" className="w-52 shrink-0 overflow-y-auto border-r bg-white p-2 text-sm">
          {grouped.map((g) => (
            <div key={g.title} className="mb-3">
              <h2 className="mb-1 text-xs font-semibold text-slate-600">{g.title}</h2>
              <ul>
                {g.kinds.map((k) => (
                  <li key={k.kind}>
                    <button
                      type="button"
                      title={k.summary}
                      className="w-full rounded px-2 py-1 text-left hover:bg-slate-100"
                      onClick={() => edit([{ op: "add_node", kind: k.kind, name: k.title }])}
                    >
                      Add {k.title.toLowerCase()}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>
        <main className="relative min-w-0 flex-1" aria-label="Design canvas">
          {state.ir.nodes.length === 0 && (
            <p className="absolute inset-x-0 top-8 z-10 mx-auto w-80 rounded border bg-white p-3 text-sm">
              Start from a reference pattern in the Guide tab, describe the use case in the architect
              chat, or add components from the list.
            </p>
          )}
          <ReactFlow
            nodes={nodes}
            edges={graph.edges}
            nodeTypes={nodeTypes}
            onNodesChange={onNodesChange}
            onConnect={onConnect}
            onNodeClick={(_, n) => {
              setSelected(n.id);
              setTab("inspect");
            }}
            onEdgesDelete={(edges) =>
              edit(edges.map((e) => ({ op: "disconnect", from: e.source, to: e.target })))
            }
            onNodesDelete={(gone) => edit(gone.map((n) => ({ op: "remove_node", id: n.id })))}
            fitView
          >
            <Background />
            <Controls />
          </ReactFlow>
        </main>
        <aside className="flex w-96 shrink-0 flex-col border-l bg-slate-50" aria-label="Design details">
          <Tabs label="Design details" tabs={TABS} selected={tab} onSelect={setTab}>
            {tab === "inspect" && (
              <AiInspector ir={state.ir} node={node} kinds={kinds} evaluation={evaluation} onOps={edit} />
            )}
            {tab === "review" &&
              (evaluation ? (
                <Review
                  evaluation={evaluation}
                  ir={state.ir}
                  onOps={edit}
                  onSelect={(id) => {
                    setSelected(id);
                    setTab("inspect");
                  }}
                />
              ) : (
                <p role="status">Evaluating…</p>
              ))}
            {tab === "cost" && (evaluation ? <Cost evaluation={evaluation} /> : <p role="status">Evaluating…</p>)}
            {tab === "budgets" &&
              (evaluation ? <Budgets evaluation={evaluation} ir={state.ir} /> : <p role="status">Evaluating…</p>)}
            {tab === "compare" && <AiCompare ir={state.ir} version={state.version} />}
            {tab === "guide" && <AiGuide state={state} lens={lens} run={run} />}
            {tab === "ship" && <AiShip state={state} lens={lens} onState={show} onFailedNodes={setFailed} />}
          </Tabs>
        </aside>
      </div>
    </div>
  );
}

export function AiEditor({ projectId }: { projectId: string }) {
  return (
    <ReactFlowProvider>
      <Canvas projectId={projectId} />
    </ReactFlowProvider>
  );
}
