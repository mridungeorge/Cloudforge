"use client";

import {
  applyNodeChanges,
  Background,
  Controls,
  getViewportForBounds,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Connection,
  type Edge as FlowEdge,
  type NodeChange,
} from "@xyflow/react";
import { toPng, toSvg } from "html-to-image";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import {
  api,
  CLOUD_NAMES,
  type Catalog,
  type Cloud,
  type Layout,
  type Op,
  type Priority,
  type ProjectState,
} from "@/lib/api";
import {
  autoLayout,
  connectOp,
  INTERNET,
  isContainer,
  toFlow,
  type CanvasNode,
} from "@/lib/graph";
import { ChatPanel } from "./ChatPanel";
import { Compare } from "./Compare";
import { ExportButton } from "./ExportButton";
import { LabEvidence } from "./LabEvidence";
import { Suppressions } from "./Suppressions";
import { Inspector } from "./Inspector";
import { LogoMark } from "./Logo";
import { nodeTypes } from "./NodeViews";
import { Assistant } from "./Assistant";
import { Simulate } from "./Simulate";
import { Library } from "./Library";
import { Priorities } from "./Priorities";
import { Summary, type Evaluation } from "./Summary";

const DRAG_TYPE = "application/cloudforge-kind";

function download(url: string, name: string) {
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
}

// Loaded only when asked for, so the 3D libraries stay out of the first page load.
const Scene3D = dynamic(() => import("./Scene3D"), {
  ssr: false,
  loading: () => <p className="p-8">Loading the 3D view…</p>,
});

function Canvas({ projectId }: { projectId: string }) {
  const flow = useReactFlow<CanvasNode>();
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [state, setState] = useState<ProjectState | null>(null);
  const [nodes, setNodes] = useState<CanvasNode[]>([]);
  const [selectedEdge, setSelectedEdge] = useState<string | null>(null);
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(0);
  // The provider lens: it changes names and figures, never the graph.
  const [cloud, setCloud] = useState<Cloud>("aws");
  const [comparing, setComparing] = useState(false);
  const [ranking, setRanking] = useState(false);
  const [browsing, setBrowsing] = useState(false);
  const [assisting, setAssisting] = useState(false);
  const [simulating, setSimulating] = useState(false);
  const [labbing, setLabbing] = useState(false);
  const [spatial, setSpatial] = useState(false);
  // Phones show one pane at a time and fold the tools away; wider screens show everything.
  const [pane, setPane] = useState<Pane>("diagram");
  const [toolsOpen, setToolsOpen] = useState(false);
  const phone = useSyncExternalStore(subscribePhone, isPhone, () => false);
  // While a part is dragged over the diagram, by mouse or by touch: the group box it would join, if any.
  const [drop, setDrop] = useState<{ parent: string | null } | null>(null);
  const dragKind = useRef<string | null>(null);
  const toolsButton = useRef<HTMLButtonElement>(null);
  const toolsMenu = useRef<HTMLDivElement>(null);
  // A part being dragged by touch from the phone's parts sheet: where the finger is, and whether it is over the diagram.
  const [carry, setCarry] = useState<{ kind: string; title: string; x: number; y: number; over: boolean } | null>(null);
  const paneClass = (p: Pane) => (pane === p ? "flex min-w-0 max-md:flex-1" : "flex max-md:hidden");
  const [suppressing, setSuppressing] = useState(false);
  const [evaluation, setEvaluation] = useState<Evaluation | null>(null);
  const [traced, setTraced] = useState<{ on: string[]; failed: string[] }>({ on: [], failed: [] });
  // Edits run one at a time so that each is based on the version the previous one produced.
  const latest = useRef<ProjectState | null>(null);
  const queue = useRef<Promise<unknown>>(Promise.resolve());

  const kinds = useMemo(
    () => new Map((catalog?.kinds ?? []).map((k) => [k.kind, k])),
    [catalog],
  );
  const graph = useMemo(
    () => (state ? toFlow(state.ir, state.layout, kinds, cloud) : { nodes: [], edges: [] }),
    [state, kinds, cloud],
  );

  const show = useCallback((next: ProjectState) => {
    latest.current = next;
    setState(next);
  }, []);

  const run = useCallback(
    (task: () => Promise<void>) => {
      setBusy((n) => n + 1);
      queue.current = queue.current
        .then(async () => {
          setError("");
          await task();
        })
        .catch(async (e: Error) => {
          setError(e.message);
          // Redraw from the server so a refused drag snaps back.
          show(await api.getProject(projectId));
        })
        .catch(() => {})
        .finally(() => setBusy((n) => n - 1));
    },
    [projectId, show],
  );

  useEffect(() => {
    Promise.all([api.catalog(), api.getProject(projectId)]).then(
      async ([c, p]) => {
        setCatalog(c);
        // Place nodes that have no saved position, such as in a design made through the API.
        // Shown only: it is saved with the next move, so a viewer can open it too.
        if ((p.ir.nodes ?? []).some((n) => !p.layout[n.id])) {
          const auto = await autoLayout(p.ir, new Map(c.kinds.map((k) => [k.kind, k])));
          show({ ...p, layout: { ...auto, ...p.layout } });
          return;
        }
        show(p);
      },
      (e: Error) => setError(e.message),
    );
  }, [projectId, show]);

  useEffect(() => {
    setNodes(
      graph.nodes.map((n) => {
        const trace = traced.failed.includes(n.id)
          ? ("failed" as const)
          : traced.on.includes(n.id)
            ? ("on" as const)
            : undefined;
        return {
          ...n,
          selected: n.id === selectedNode,
          className: n.id === drop?.parent ? "drop-target" : undefined,
          data: { ...n.data, trace },
        };
      }),
    );
  }, [graph, selectedNode, traced, drop?.parent]);

  const saveLayout = useCallback(
    async (patch: Layout) => {
      const current = latest.current!;
      const layout = { ...current.layout, ...patch };
      await api.saveLayout(projectId, current.version, layout);
      show({ ...current, layout });
    },
    [projectId, show],
  );

  /** Apply ops, then place whatever they created. */
  const edit = useCallback(
    (ops: Op[], placeNew?: { x: number; y: number }, patch?: Layout) =>
      run(async () => {
        const before = latest.current!;
        const next = await api.edit(projectId, before.version, ops);
        show(next);
        const old = new Set((before.ir.nodes ?? []).map((n) => n.id));
        const added = (next.ir.nodes ?? []).find((n) => !old.has(n.id));
        if (added && placeNew) {
          setSelectedNode(added.id);
          await saveLayout({ ...patch, [added.id]: placeNew });
        } else if (patch) {
          await saveLayout(patch);
        }
      }),
    [projectId, run, show, saveLayout],
  );

  /** Absolute canvas rectangle of every node, from the live canvas state. */
  const containerAt = useCallback(
    (point: { x: number; y: number }, childKind: string, skip?: string) => {
      const allowed = kinds.get(childKind)?.allowed_parents ?? [];
      const hits = flow.getNodes().filter((n) => {
        if (n.type !== "container" || n.id === skip) return false;
        const internal = flow.getInternalNode(n.id)!.internals.positionAbsolute;
        return (
          point.x >= internal.x &&
          point.y >= internal.y &&
          point.x <= internal.x + (n.width ?? 0) &&
          point.y <= internal.y + (n.height ?? 0)
        );
      });
      // Prefer a container that accepts this kind; the smallest one is the innermost.
      const ranked = hits.sort(
        (a, b) =>
          Number(allowed.includes(b.data.kind)) - Number(allowed.includes(a.data.kind)) ||
          a.width! * a.height! - b.width! * b.height!,
      );
      const parent = ranked[0];
      if (!parent) return { parent: null, position: point };
      const origin = flow.getInternalNode(parent.id)!.internals.positionAbsolute;
      return {
        parent: parent.id,
        position: { x: point.x - origin.x, y: point.y - origin.y },
      };
    },
    [flow, kinds],
  );

  // The group box a part dragged to this screen point would join, shown before it is dropped.
  const dropAt = useCallback(
    (x: number, y: number, kindName: string) => {
      const { parent } = containerAt(flow.screenToFlowPosition({ x, y }), kindName);
      const parentKind = parent ? flow.getNode(parent)?.data.kind : undefined;
      const fits = !!parentKind && !!kinds.get(kindName)?.allowed_parents.includes(parentKind as string);
      const next = fits ? parent : null;
      setDrop((d) => (d && d.parent === next ? d : { parent: next }));
    },
    [containerAt, flow, kinds],
  );

  // The phone's Tools dropdown closes on Escape or a tap outside it, like a native menu.
  useEffect(() => {
    if (!toolsOpen) return;
    const outside = (e: PointerEvent) => {
      const t = e.target as Node;
      if (!toolsMenu.current?.contains(t) && !toolsButton.current?.contains(t)) setToolsOpen(false);
    };
    const escape = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setToolsOpen(false);
      toolsButton.current?.focus();
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [toolsOpen]);

  const addNode = useCallback(
    (kindName: string, point?: { x: number; y: number }) => {
      const kind = kinds.get(kindName)!;
      let parent: string | null = null;
      let position: { x: number; y: number } | undefined;
      if (point) {
        ({ parent, position } = containerAt(point, kindName));
      } else {
        // Keyboard path: into the selected container, else the first one that fits.
        const fits = (latest.current!.ir.nodes ?? []).filter((n) =>
          kind.allowed_parents.includes(n.kind),
        );
        parent = (fits.find((n) => n.id === selectedNode) ?? fits[0])?.id ?? null;
      }
      const count = (latest.current!.ir.nodes ?? []).filter((n) => n.kind === kindName).length;
      const name = count ? `${kind.title} ${count + 1}` : kind.title;
      edit([{ op: "add_node", kind: kindName, name, parent }], position);
    },
    [kinds, containerAt, selectedNode, edit],
  );

  const onNodeDragStop = useCallback(
    (_: unknown, dragged: CanvasNode) => {
      if (dragged.id === INTERNET) {
        run(() => saveLayout({ [INTERNET]: dragged.position }));
        return;
      }
      const size = { width: dragged.width, height: dragged.height };
      const absolute = flow.getInternalNode(dragged.id)!.internals.positionAbsolute;
      const corner = { x: absolute.x + 5, y: absolute.y + 5 };
      const target = containerAt(corner, dragged.data.kind, dragged.id);
      const irNode = latest.current!.ir.nodes!.find((n) => n.id === dragged.id)!;
      if (target.parent === (irNode.parent ?? null)) {
        run(() => saveLayout({ [dragged.id]: { ...dragged.position, ...size } }));
        return;
      }
      const moved = { x: target.position.x - 5, y: target.position.y - 5, ...size };
      edit([{ op: "update_node", id: dragged.id, parent: target.parent }], undefined, {
        [dragged.id]: moved,
      });
    },
    [flow, containerAt, edit, run, saveLayout],
  );

  const onNodesChange = useCallback(
    (changes: NodeChange<CanvasNode>[]) => {
      setNodes((current) => applyNodeChanges(changes, current));
      for (const change of changes) {
        if (change.type === "dimensions" && change.resizing === false) {
          const node = flow.getNode(change.id);
          if (node) {
            run(() =>
              saveLayout({
                [node.id]: { ...node.position, width: node.width, height: node.height },
              }),
            );
          }
        }
      }
    },
    [flow, run, saveLayout],
  );

  const onConnect = useCallback(
    ({ source, target }: Connection) => {
      const node = latest.current!.ir.nodes!.find((n) => n.id === target);
      if (node) edit([connectOp(source, node)]);
    },
    [edit],
  );

  const history = useCallback(
    (direction: "undo" | "redo") => run(async () => show(await api[direction](projectId))),
    [projectId, run, show],
  );

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey)) return;
      if ((event.target as HTMLElement).closest("input, textarea, select")) return;
      const key = event.key.toLowerCase();
      if (key === "z" || key === "y") {
        event.preventDefault();
        history(key === "y" || event.shiftKey ? "redo" : "undo");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [history]);

  const exportImage = async (format: "svg" | "png") => {
    const bounds = flow.getNodesBounds(flow.getNodes());
    const width = Math.ceil(bounds.width) + 80;
    const height = Math.ceil(bounds.height) + 80;
    const view = getViewportForBounds(bounds, width, height, 0.1, 1, 0.02);
    const element = document.querySelector<HTMLElement>(".react-flow__viewport")!;
    const render = format === "png" ? toPng : toSvg;
    const url = await render(element, {
      backgroundColor: "#ffffff",
      width,
      height,
      style: {
        width: `${width}px`,
        height: `${height}px`,
        transform: `translate(${view.x}px, ${view.y}px) scale(${view.zoom})`,
      },
    });
    download(url, `${latest.current!.name}.${format}`);
  };

  /** Show what the architect saved, placing only the nodes that have no position yet. */
  const refreshAfterChat = useCallback(
    () =>
      run(async () => {
        const next = await api.getProject(projectId);
        show(next);
        const unplaced = (next.ir.nodes ?? []).filter((n) => !next.layout[n.id]);
        if (!unplaced.length) return;
        const auto = await autoLayout(next.ir, kinds);
        const fresh = Object.keys(next.layout).length === 0;
        await saveLayout(
          fresh ? auto : Object.fromEntries(unplaced.map((n) => [n.id, auto[n.id]])),
        );
        requestAnimationFrame(() => flow.fitView());
      }),
    [projectId, run, show, saveLayout, kinds, flow],
  );

  if (!state || !catalog) {
    return <p className="p-8">{error || "Loading…"}</p>;
  }

  const edges: FlowEdge[] = graph.edges.map((e) => ({ ...e, selected: e.id === selectedEdge }));
  const groups = [...new Set(catalog.kinds.map((k) => k.group))];

  return (
    <div className="flex h-dvh flex-col">
      <header className="relative flex flex-wrap items-center gap-2 border-b bg-white px-3 py-2">
        <Link href="/projects" className="flex items-center gap-2 font-semibold">
          <LogoMark />
          <span className="max-md:sr-only">CloudForge</span>
        </Link>
        <h1 className="min-w-0 truncate text-base font-normal text-slate-500 max-md:max-w-[40vw]">{state.name}</h1>
        <span className="text-xs text-slate-500" data-testid="version">
          v{state.version}
        </span>
        <span className="text-xs text-slate-500" role="status" data-testid="saving">
          {busy ? "Saving…" : "Saved"}
        </span>
        <button
          type="button"
          ref={toolsButton}
          className="btn ml-auto md:hidden"
          aria-haspopup="true"
          aria-expanded={toolsOpen}
          aria-controls="editor-tools"
          onClick={() => setToolsOpen(!toolsOpen)}
        >
          Tools <span aria-hidden="true">▾</span>
        </button>
        <fieldset className="flex items-center gap-2 text-sm max-md:w-full md:ml-4 md:gap-1 md:overflow-x-auto">
          <legend className="sr-only">Cloud</legend>
          {/* Phones pick the cloud from a native dropdown; wider screens keep the row of buttons. */}
          {phone && (
          <select
            aria-label="Cloud"
            className="btn"
            value={cloud}
            onChange={(e) => setCloud(e.target.value as Cloud)}
          >
            {(Object.keys(CLOUD_NAMES) as Cloud[]).map((name) => (
              <option key={name} value={name}>
                {CLOUD_NAMES[name]}
              </option>
            ))}
          </select>
          )}
          {(Object.keys(CLOUD_NAMES) as Cloud[]).map((name) => (
            <label
              key={name}
              className={`btn cursor-pointer max-md:hidden ${cloud === name ? "border-blue-600 font-semibold" : ""}`}
            >
              <input
                type="radio"
                name="cloud"
                className="sr-only"
                checked={cloud === name}
                onChange={() => setCloud(name)}
              />
              {CLOUD_NAMES[name]}
            </label>
          ))}
          <button className="btn" aria-pressed={comparing} onClick={() => setComparing(!comparing)}>
            Compare
          </button>
        </fieldset>
        <div
          id="editor-tools"
          ref={toolsMenu}
          className={`md:contents ${
            toolsOpen
              ? "fade-in absolute top-12 right-2 z-30 flex max-h-[70dvh] w-[min(22rem,calc(100vw-1rem))] flex-col gap-2 overflow-y-auto rounded-lg border bg-white p-3 shadow-lg"
              : "max-md:hidden"
          }`}
          onClick={(e) => {
            // A command closes the dropdown; the export controls keep it open to show their result.
            const hit = (e.target as HTMLElement).closest("button, a");
            if (hit && !hit.closest("[data-keep-open]") && toolsOpen) setToolsOpen(false);
          }}
        >
        <p className="text-xs text-slate-500 md:hidden">Edit</p>
        <div className="flex flex-wrap items-center gap-2 md:ml-auto">
          <button className="btn" disabled={!state.can_undo} onClick={() => history("undo")}>
            Undo
          </button>
          <button className="btn" disabled={!state.can_redo} onClick={() => history("redo")}>
            Redo
          </button>
          <button
            className="btn"
            onClick={() =>
              run(async () => {
                await saveLayout(await autoLayout(latest.current!.ir, kinds));
                requestAnimationFrame(() => flow.fitView());
              })
            }
          >
            Auto layout
          </button>
          <button className="btn" disabled={spatial} onClick={() => exportImage("svg")}>
            SVG
          </button>
          <button className="btn" disabled={spatial} onClick={() => exportImage("png")}>
            PNG
          </button>
        </div>
        <p className="text-xs text-slate-500 md:hidden">Panels and export</p>
        <div className="flex w-full flex-wrap items-center gap-2">
          <button className="btn" aria-pressed={ranking} onClick={() => setRanking(!ranking)}>
            Priorities
          </button>
          <button className="btn" aria-pressed={browsing} onClick={() => setBrowsing(!browsing)}>
            Library
          </button>
          <button className="btn" aria-pressed={assisting} onClick={() => setAssisting(!assisting)}>
            Assistant
          </button>
          <button
            className="btn"
            aria-pressed={simulating}
            onClick={() => {
              setSimulating(!simulating);
              setTraced({ on: [], failed: [] });
            }}
          >
            Simulate
          </button>
          <button className="btn" aria-pressed={labbing} onClick={() => setLabbing(!labbing)}>
            Lab evidence
          </button>
          <button
            className="btn"
            aria-pressed={suppressing}
            onClick={() => setSuppressing(!suppressing)}
          >
            Suppressions
          </button>
          <button className="btn" aria-pressed={spatial} onClick={() => setSpatial(!spatial)}>
            3D view
          </button>
          <a className="link text-sm" href={`/members/${projectId}`}>
            Members and data
          </a>
          <div data-keep-open className="contents">
            <ExportButton key={cloud} projectId={projectId} cloud={cloud} />
          </div>
        </div>
        </div>
      </header>
      {error && (
        <div role="alert" className="flex justify-between bg-red-50 px-3 py-2 text-sm text-red-800">
          <span>Not applied: {error}</span>
          <button onClick={() => setError("")}>Dismiss</button>
        </div>
      )}
      <Summary ir={state.ir} cloud={cloud} onOps={(ops) => edit(ops)} onResult={setEvaluation} />
      {ranking && (
        <Priorities
          projectId={projectId}
          current={(state.ir.requirements?.priorities ?? []) as Priority[]}
          version={state.version}
          cloud={cloud}
          onAccept={(priorities, base) =>
            run(async () => {
              show(await api.applyPriorities(projectId, priorities, base));
              await saveLayout(await autoLayout(latest.current!.ir, kinds));
            })
          }
          onClose={() => setRanking(false)}
        />
      )}
      {browsing && (
        <Library
          projectId={projectId}
          version={state.version}
          cloud={cloud}
          onApply={(entry, base) =>
            run(async () => {
              show(await api.applyEntry(projectId, entry, base));
              await saveLayout(await autoLayout(latest.current!.ir, kinds));
            })
          }
          onClose={() => setBrowsing(false)}
        />
      )}
      {suppressing && (
        <Suppressions ir={state.ir} onOps={(ops) => edit(ops)} onClose={() => setSuppressing(false)} />
      )}
      {labbing && <LabEvidence projectId={projectId} onClose={() => setLabbing(false)} />}
      {simulating && (
        <Simulate
          ir={state.ir}
          cloud={cloud}
          onTrace={setTraced}
          onClose={() => {
            setSimulating(false);
            setTraced({ on: [], failed: [] });
          }}
        />
      )}
      {assisting && (
        <Assistant
          projectId={projectId}
          version={state.version}
          onApply={(ops, base) => run(async () => show(await api.edit(projectId, base, ops)))}
          onClose={() => setAssisting(false)}
        />
      )}
      {comparing && (
        <Compare ir={state.ir} kinds={kinds} onClose={() => setComparing(false)} />
      )}
      <div className="flex min-h-0 flex-1 max-md:flex-col">
        <div className={paneClass("chat")}>
          <ChatPanel
            projectId={projectId}
            version={state.version}
            onChanged={refreshAfterChat}
            onReject={() => history("undo")}
          />
        </div>
        <nav
          aria-label="Palette"
          hidden={spatial}
          className={`w-48 shrink-0 overflow-y-auto border-r bg-white p-3 max-md:order-last max-md:max-h-[55%] max-md:w-full max-md:rounded-t-xl max-md:border-t max-md:border-r-0 max-md:pt-0 max-md:shadow-[0_-8px_24px_rgb(15_23_42/0.12)] ${
            pane === "parts" ? "fade-in" : "max-md:hidden"
          }`}
        >
          {/* On phones the parts sit under a shortened diagram, so a part can be dragged straight onto it. */}
          <div className="sticky top-0 z-10 -mx-3 mb-2 flex items-center justify-between bg-white px-3 pt-3 pb-1 md:hidden">
            <h2 className="text-sm font-semibold">Add a part</h2>
            <button
              type="button"
              className="btn"
              onClick={() => {
                setPane("diagram");
                requestAnimationFrame(() => flow.fitView());
              }}
            >
              Done
            </button>
          </div>
          <p className="mb-2 text-xs text-slate-500">
            <span className="max-md:hidden">Drag onto the canvas, or press Enter.</span>
            <span className="md:hidden">Tap a part to add it, or drag it by its handle onto the diagram.</span>
          </p>
          {groups.map((group) => (
            <div key={group} className="mb-3">
              <h2 className="mb-1 text-xs font-semibold text-slate-600 first-letter:uppercase">{group}</h2>
              <div className="max-md:grid max-md:grid-cols-2 max-md:gap-2">
              {catalog.kinds
                .filter((k) => k.group === group)
                .map((k) => (
                  <div key={k.kind} className="mb-1 flex max-md:mb-0">
                  <button
                    className="btn block w-full min-w-0 cursor-grab whitespace-normal text-left max-md:min-h-11 max-md:rounded-r-none"
                    draggable
                    data-kind={k.kind}
                    onDragStart={(e) => {
                      e.dataTransfer.setData(DRAG_TYPE, k.kind);
                      e.dataTransfer.effectAllowed = "copy";
                      dragKind.current = k.kind;
                    }}
                    onDragEnd={() => {
                      dragKind.current = null;
                      setDrop(null);
                    }}
                    onClick={(e) => {
                      // detail 0 means the click came from the keyboard; a touch screen has no drag.
                      if (e.detail === 0 || matchMedia("(pointer: coarse)").matches) {
                        addNode(k.kind);
                        setPane("diagram");
                      }
                    }}
                    onDoubleClick={() => addNode(k.kind)}
                    title={isContainer(k.kind, kinds) ? "Container" : "Resource"}
                  >
                    {k.title}
                  </button>
                  {/* Touch drag: a dedicated handle, so the rest of the sheet still scrolls. Tapping the part is the
                      one-tap and keyboard alternative. */}
                  <span
                    aria-hidden="true"
                    className="btn flex w-9 shrink-0 cursor-grab touch-none items-center justify-center rounded-l-none border-l-0 px-0 select-none md:hidden"
                    onPointerDown={(e) => {
                      if (e.button !== 0) return;
                      e.currentTarget.setPointerCapture(e.pointerId);
                      setCarry({ kind: k.kind, title: k.title, x: e.clientX, y: e.clientY, over: false });
                    }}
                    onPointerMove={(e) => {
                      if (!e.currentTarget.hasPointerCapture(e.pointerId)) return;
                      const under = document.elementFromPoint(e.clientX, e.clientY);
                      const over = !!under?.closest("main") && !under.closest("nav");
                      setCarry({ kind: k.kind, title: k.title, x: e.clientX, y: e.clientY, over });
                      if (over && !spatial) dropAt(e.clientX, e.clientY, k.kind);
                      else setDrop(null);
                    }}
                    onPointerUp={(e) => {
                      if (carry?.over && !spatial) {
                        addNode(k.kind, flow.screenToFlowPosition({ x: e.clientX, y: e.clientY }));
                        setPane("diagram");
                      }
                      setCarry(null);
                      setDrop(null);
                    }}
                    onLostPointerCapture={() => {
                      setCarry(null);
                      setDrop(null);
                    }}
                  >
                    <svg width="12" height="16" viewBox="0 0 12 16" fill="currentColor" className="text-slate-500">
                      <circle cx="3" cy="3" r="1.5" /><circle cx="9" cy="3" r="1.5" />
                      <circle cx="3" cy="8" r="1.5" /><circle cx="9" cy="8" r="1.5" />
                      <circle cx="3" cy="13" r="1.5" /><circle cx="9" cy="13" r="1.5" />
                    </svg>
                  </span>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </nav>
        <main
          className={`min-w-0 flex-1 ${pane === "diagram" || pane === "parts" ? "" : "max-md:hidden"} ${
            drop ? "outline-2 -outline-offset-4 outline-blue-600 outline-dashed" : ""
          }`}
          onDragOver={(e) => {
            e.preventDefault();
            if (dragKind.current && !spatial) {
              e.dataTransfer.dropEffect = "copy";
              dropAt(e.clientX, e.clientY, dragKind.current);
            }
          }}
          onDragLeave={(e) => {
            if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDrop(null);
          }}
          onDrop={(e) => {
            e.preventDefault();
            setDrop(null);
            if (spatial) return;
            const kind = e.dataTransfer.getData(DRAG_TYPE);
            if (kinds.has(kind)) {
              addNode(kind, flow.screenToFlowPosition({ x: e.clientX, y: e.clientY }));
            }
          }}
        >
          {spatial ? (
            <Scene3D
              nodes={nodes}
              edges={edges}
              findings={evaluation?.review.findings ?? []}
              selectedNode={selectedNode}
              selectedEdge={selectedEdge}
              onSelectNode={(id) => {
                setSelectedNode(id === INTERNET ? null : id);
                setSelectedEdge(null);
              }}
            />
          ) : (
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            onNodesChange={onNodesChange}
            // A phone sees only a corner of the diagram at full size, so it opens fitted to the screen.
            onInit={(instance) => {
              if (matchMedia("(max-width: 767px)").matches) requestAnimationFrame(() => instance.fitView());
            }}
            onNodeDragStop={onNodeDragStop}
            onConnect={onConnect}
            onNodeClick={(_, node) => {
              setSelectedNode(node.id === INTERNET ? null : node.id);
              setSelectedEdge(null);
            }}
            onEdgeClick={(_, edge) => {
              setSelectedEdge(edge.id);
              setSelectedNode(null);
            }}
            onPaneClick={() => {
              setSelectedNode(null);
              setSelectedEdge(null);
            }}
            deleteKeyCode={["Delete", "Backspace"]}
            onBeforeDelete={async ({ nodes: gone, edges: cut }) => {
              // The server owns the graph: send ops instead of letting the canvas delete.
              const ids = new Set(gone.map((n) => n.id));
              const ops: Op[] = gone
                .filter((n) => !n.parentId || !ids.has(n.parentId))
                .map((n) => ({ op: "remove_node", id: n.id }));
              for (const e of cut) {
                if (!ids.has(e.source) && !ids.has(e.target)) {
                  ops.push({ op: "disconnect", from: e.source, to: e.target });
                }
              }
              if (ops.length) edit(ops);
              return false;
            }}
            minZoom={0.1}
          >
            <Background />
            <Controls />
          </ReactFlow>
          )}
        </main>
        <div className={paneClass("details")}>
        <Inspector
          ir={state.ir}
          kinds={kinds}
          node={state.ir.nodes?.find((n) => n.id === selectedNode) ?? null}
          edge={state.ir.edges?.find((e) => `${e.from}->${e.to}` === selectedEdge) ?? null}
          onOps={(ops) => edit(ops)}
          evaluation={evaluation}
          cloud={cloud}
        />
        </div>
      </div>
      {carry && (
        <div
          aria-hidden="true"
          className="pointer-events-none fixed top-0 left-0 z-50 rounded-md border border-blue-600 bg-white px-3 py-2 text-sm font-medium shadow-lg"
          style={{ transform: `translate(${carry.x - 40}px, ${carry.y - 44}px)` }}
        >
          {carry.title}
        </div>
      )}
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
              if (p === "diagram" || p === "parts") requestAnimationFrame(() => flow.fitView());
            }}
          >
            {label}
          </button>
        ))}
      </div>
    </div>
  );
}

// The phone layout's breakpoint, as Tailwind's md. Controls that only phones show are left out of the page
// elsewhere, so their text never doubles up with the desktop controls.
const PHONE = "(max-width: 767px)";
function subscribePhone(onChange: () => void) {
  const query = matchMedia(PHONE);
  query.addEventListener("change", onChange);
  return () => query.removeEventListener("change", onChange);
}
function isPhone() {
  return matchMedia(PHONE).matches;
}

type Pane = "diagram" | "chat" | "parts" | "details";
const PANES: [Pane, string][] = [
  ["diagram", "Diagram"],
  ["chat", "Chat"],
  ["parts", "Parts"],
  ["details", "Details"],
];

export function Editor({ projectId }: { projectId: string }) {
  return (
    <ReactFlowProvider>
      <Canvas projectId={projectId} />
    </ReactFlowProvider>
  );
}
