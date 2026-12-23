"use client";

import { LoadState } from "@/components/LoadState";
import {
  applyNodeChanges,
  Background,
  Controls,
  Handle,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Connection,
  type NodeChange,
  type NodeProps,
} from "@xyflow/react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { api, type Op } from "@/lib/api";
import {
  aiApi,
  aiTemplates,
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
import { isPhone, PANES, subscribePhone, type Pane } from "@/lib/phone";
import { ChatPanel } from "../ChatPanel";
import { Options } from "../Options";
import { Review as TeamReview } from "../Review";
import { Templates } from "../Templates";
import { AiCompare } from "./AiCompare";
import { Budgets, Cost, Review } from "./AiFigures";
import { AiGuide } from "./AiGuide";
import { AiInspector } from "./AiInspector";
import { AiShip } from "./AiShip";
import { AiSuggestions } from "./AiSuggestions";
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
  { id: "review", title: "Findings" },
  { id: "cost", title: "Cost" },
  { id: "budgets", title: "Budgets" },
  { id: "compare", title: "Compare" },
  { id: "guide", title: "Guide" },
  { id: "ship", title: "Export" },
];

const QUESTIONS = ["What am I doing wrong?", "What should I improve first?", "What am I missing?"];

function Canvas({ projectId }: { projectId: string }) {
  const [kinds, setKinds] = useState<Map<string, AiKind>>(new Map());
  const [state, setState] = useState<AiState | null>(null);
  // Several open designs are told apart by their tab titles.
  const title = state?.name;
  useEffect(() => {
    if (title) document.title = `${title} · CloudForge`;
  }, [title]);
  const [evaluation, setEvaluation] = useState<Evaluation | null>(null);
  const [nodes, setNodes] = useState<AiCanvasNode[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [failed, setFailed] = useState<string[]>([]);
  const [lens, setLens] = useState<Lens>("direct");
  const [tab, setTab] = useState("inspect");
  const [chat, setChat] = useState(false);
  const [panel, setPanel] = useState<"suggestions" | "options" | "review" | null>(null);
  // Phones show one pane at a time, as the cloud editor does; wider screens show them side by side.
  const [pane, setPane] = useState<Pane>("diagram");
  const [toolsOpen, setToolsOpen] = useState(false);
  const phone = useSyncExternalStore(subscribePhone, isPhone, () => false);
  const flow = useReactFlow();
  const fit = useCallback(() => requestAnimationFrame(() => flow.fitView()), [flow]);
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

  const design = state?.ir;
  const loadOptions = useCallback(() => aiApi.options(design!, lens), [design, lens]);
  const toggle = (name: typeof panel) => {
    setPanel((open) => (open === name ? null : name));
    setToolsOpen(false); // the panel needs the room on a phone
  };

  useEffect(() => {
    aiApi.catalog().then((c) => setKinds(new Map(c.kinds.map((k) => [k.kind, k]))), () => {});
    aiApi.get(projectId).then(show, (e: Error) => setError(e.message));
  }, [projectId, show]);

  // Only the design and the lens change the figures: a layout save makes a new state but the same
  // design, so it is not evaluated again. A reply that arrives after a newer request is dropped.
  useEffect(() => {
    if (!design) return;
    let current = true;
    aiApi.evaluate(design, lens).then(
      (result) => current && setEvaluation(result),
      (e: Error) => {
        if (!current) return;
        setEvaluation(null);
        setError(e.message);
      },
    );
    return () => {
      current = false;
    };
  }, [design, lens]);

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
        // Enter or Space on a focused part selects it without a click.
        if (change.type === "select" && change.selected) {
          setSelected(change.id);
          setTab("inspect");
        }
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
    return <LoadState error={error} />;
  }
  const node = state.ir.nodes.find((n) => n.id === selected) ?? null;
  const grouped = COLUMNS.map((c) => ({
    ...c,
    kinds: [...kinds.values()].filter((k) => c.groups.includes(k.group)),
  }));

  return (
    <div className="flex h-dvh flex-col">
      <header className="flex flex-wrap items-center gap-2 border-b bg-white px-3 py-2">
        <Link className="text-sm underline" href="/projects">
          Designs
        </Link>
        <h1 className="min-w-0 truncate font-semibold max-md:max-w-[50vw]">{state.name}</h1>
        <span className="text-xs text-slate-500">AI design, version {state.version}</span>
        <label className="flex items-center gap-1 text-sm md:ml-auto">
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
        <button
          type="button"
          className="btn ml-auto md:hidden"
          aria-expanded={toolsOpen}
          aria-controls="ai-tools"
          onClick={() => setToolsOpen(!toolsOpen)}
        >
          Tools <span aria-hidden="true">▾</span>
        </button>
        <div
          id="ai-tools"
          className={`flex flex-wrap items-center gap-2 max-md:w-full ${toolsOpen ? "" : "max-md:hidden"}`}
        >
          <button type="button" className="btn" disabled={!state.can_undo} onClick={() => run(() => aiApi.undo(projectId))}>
            Undo
          </button>
          <button type="button" className="btn" disabled={!state.can_redo} onClick={() => run(() => aiApi.redo(projectId))}>
            Redo
          </button>
          <button
            type="button"
            className="btn"
            aria-pressed={panel === "suggestions"}
            onClick={() => toggle("suggestions")}
          >
            Suggestions
          </button>
          <button type="button" className="btn" aria-pressed={panel === "options"} onClick={() => toggle("options")}>
            Options
          </button>
          <button type="button" className="btn" aria-pressed={panel === "review"} onClick={() => toggle("review")}>
            Review
          </button>
          <Link className="btn" href={`/members/${projectId}`}>
            Share
          </Link>
          <button type="button" className="btn max-md:hidden" aria-pressed={chat} onClick={() => setChat((c) => !c)}>
            Architect chat
          </button>
        </div>
      </header>
      {error && (
        <p role="alert" className="flex items-center gap-2 border-b bg-red-50 px-3 py-1 text-sm text-red-700">
          <span className="flex-1">{error}</span>
          <button type="button" className="underline" onClick={() => setError("")}>
            Dismiss
          </button>
        </p>
      )}
      {panel === "suggestions" && (
        <AiSuggestions ir={state.ir} lens={lens} onOps={edit} onClose={() => setPanel(null)} />
      )}
      {panel === "options" && (
        <Options
          title={`Design options on ${LENS_NAMES[lens]}`}
          load={loadOptions}
          onOps={edit}
          onClose={() => setPanel(null)}
        />
      )}
      {panel === "review" && (
        <TeamReview
          projectId={projectId}
          version={state.version}
          nodes={state.ir.nodes}
          selected={selected}
          onSelect={setSelected}
          onClose={() => setPanel(null)}
        />
      )}
      <div className="flex min-h-0 flex-1">
        {/* Hidden, not unmounted, so a reply in progress and a typed draft survive switching panes. */}
        <div className={`contents ${(phone ? pane === "chat" : chat) ? "" : "[&>*]:hidden"}`}>
          <ChatPanel
            projectId={projectId}
            version={state.version}
            domain="ai"
            onChanged={() => run(() => aiApi.get(projectId))}
            onReject={() => run(() => aiApi.undo(projectId))}
            questions={state.ir.nodes.length > 0 ? QUESTIONS : []}
          />
        </div>
        <nav aria-label="Components" className={`w-52 shrink-0 overflow-y-auto border-r bg-white p-2 text-sm max-md:w-full max-md:border-r-0 ${
            pane === "parts" ? "" : "max-md:hidden"
          }`}>
          {grouped.map((g) => (
            <div key={g.title} className="mb-3">
              <h2 className="mb-1 text-xs font-semibold text-slate-600">{g.title}</h2>
              <ul>
                {g.kinds.map((k) => (
                  <li key={k.kind}>
                    <button
                      type="button"
                      title={k.summary}
                      className="w-full rounded px-2 py-1 text-left hover:bg-slate-100 max-md:min-h-11"
                      onClick={() => {
                        edit([{ op: "add_node", kind: k.kind, name: k.title }]);
                        setPane("diagram");
                      }}
                    >
                      {k.title}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>
        <main className={`relative min-w-0 flex-1 ${pane === "diagram" ? "" : "max-md:hidden"}`} aria-label="Design canvas">
          {state.ir.nodes.length === 0 && (
            <section
              aria-label="Start this design"
              className="absolute inset-x-4 top-4 z-10 mx-auto max-h-[calc(100%-2rem)] max-w-5xl overflow-y-auto rounded-lg border bg-white p-4 shadow-lg"
            >
              <h2 className="font-semibold">Start this design</h2>
              <p className="mb-3 text-sm text-slate-600">
                Pick a pattern below, describe the use case in the chat, or add parts from the list.
              </p>
              <Templates
                load={aiTemplates}
                onChoose={(pattern) =>
                  run(async () => {
                    const next = await aiApi.applyPattern(projectId, latest.current!.version, pattern);
                    setTimeout(fit, 50); // once the new parts are on the canvas
                    return next;
                  })
                }
              />
            </section>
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
        <aside className={`flex w-96 shrink-0 flex-col border-l bg-white max-md:w-full max-md:border-l-0 ${
            pane === "details" ? "" : "max-md:hidden"
          }`} aria-label="Design details">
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
      <div
        role="group"
        aria-label="Show"
        className="grid grid-cols-4 border-t bg-white pb-[env(safe-area-inset-bottom)] md:hidden"
      >
        {PANES.map(([p, label]) => (
          <button
            key={p}
            type="button"
            aria-pressed={pane === p}
            className={`min-h-11 text-sm ${pane === p ? "font-semibold text-slate-900 underline decoration-2 underline-offset-4" : "text-slate-600"}`}
            onClick={() => {
              setPane(p);
              if (p === "diagram") fit();
            }}
          >
            {label}
          </button>
        ))}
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
