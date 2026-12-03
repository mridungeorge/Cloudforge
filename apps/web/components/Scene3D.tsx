"use client";
// The 3D view of the design. Read-only: it draws what the canvas and engines already hold, and
// selecting a block opens the same Inspector. The component list works from the keyboard and
// stays usable when the browser has no WebGL.
import { Edges, Line, OrbitControls } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import type { Edge as FlowEdge } from "@xyflow/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { CanvasTexture, QuadraticBezierCurve3, SRGBColorSpace, Vector3, type Mesh } from "three";
import type { CanvasNode } from "@/lib/graph";
import { buildScene, type Block, type Link, type Severity } from "@/lib/scene";

const COLOURS: Record<Severity | "plain", string> = {
  high: "#ef4444",
  medium: "#f59e0b",
  low: "#38bdf8",
  plain: "#6366f1",
};
const LEGEND: [string, string][] = [
  ["High finding", COLOURS.high],
  ["Medium finding", COLOURS.medium],
  ["Low finding", COLOURS.low],
  ["No findings", COLOURS.plain],
];

const colourOf = (b: Block) =>
  b.trace === "failed"
    ? "#7f1d1d"
    : b.trace === "on"
      ? "#22c55e"
      : COLOURS[b.severity ?? "plain"];

/** A label drawn into a texture, so no HTML is layered over the scene and no font is fetched. */
function Label({
  lines,
  position,
}: {
  lines: string[];
  position: [number, number, number];
}) {
  const key = lines.join("\n");
  const drawn = useMemo(() => {
    const rows = key.split("\n");
    const canvas = document.createElement("canvas");
    const pen = canvas.getContext("2d")!;
    const font = (row: number) => `${row ? 400 : 600} ${row ? 26 : 32}px system-ui, sans-serif`;
    const width = Math.max(
      ...rows.map((text, i) => {
        pen.font = font(i);
        return pen.measureText(text).width;
      }),
    );
    canvas.width = Math.ceil(width) + 24;
    canvas.height = rows.length * 38 + 12;
    pen.fillStyle = "rgba(15, 23, 42, 0.85)";
    pen.fillRect(0, 0, canvas.width, canvas.height);
    pen.textAlign = "center";
    pen.textBaseline = "middle";
    rows.forEach((text, i) => {
      pen.font = font(i);
      pen.fillStyle = i ? "#cbd5e1" : "#ffffff";
      pen.fillText(text, canvas.width / 2, 25 + i * 38);
    });
    const texture = new CanvasTexture(canvas);
    texture.colorSpace = SRGBColorSpace;
    return { texture, width: canvas.width / 75, height: canvas.height / 75 };
  }, [key]);
  useEffect(() => () => drawn.texture.dispose(), [drawn]);
  return (
    <sprite position={position} scale={[drawn.width * 1.4, drawn.height * 1.4, 1]} renderOrder={10}>
      <spriteMaterial map={drawn.texture} depthTest={false} transparent />
    </sprite>
  );
}

/** Places the camera once so the whole design fits, whatever the panel's shape. */
function Fit({ centre, radius }: { centre: [number, number, number]; radius: number }) {
  const camera = useThree((s) => s.camera);
  const size = useThree((s) => s.size);
  const done = useRef(false);
  useEffect(() => {
    if (done.current || !size.width || !size.height) return;
    done.current = true;
    const aspect = Math.min(size.width / size.height, 1.3);
    const distance = (1.15 * radius) / (Math.tan(Math.PI / 8) * aspect); // margin for near blocks
    camera.position.set(centre[0], distance * 0.75, centre[2] + distance * 0.66);
    camera.far = distance * 8;
    camera.lookAt(...centre);
    camera.updateProjectionMatrix();
  }, [camera, size, centre, radius]);
  return null;
}

function BlockMesh({
  block,
  selected,
  onSelect,
}: {
  block: Block;
  selected: boolean;
  onSelect: (id: string) => void;
}) {
  const [hover, setHover] = useState(false);
  const slab = block.shape === "slab";
  return (
    <group position={[block.x, block.y, block.z]}>
      <mesh
        onClick={(e) => {
          e.stopPropagation();
          onSelect(block.id);
        }}
        onPointerOver={(e) => {
          e.stopPropagation();
          setHover(true);
        }}
        onPointerOut={() => setHover(false)}
      >
        {block.shape === "sphere" ? (
          <sphereGeometry args={[0.9, 32, 24]} />
        ) : (
          <boxGeometry
            args={[block.width, block.height, block.depth]}
          />
        )}
        <meshStandardMaterial
          color={slab ? (selected ? "#475569" : "#334155") : colourOf(block)}
          emissive={selected || hover ? "#ffffff" : "#000000"}
          emissiveIntensity={selected ? 0.3 : hover ? 0.15 : 0}
          transparent={slab}
          opacity={slab ? 0.6 : 1}
          roughness={0.45}
          metalness={0.2}
        />
        {block.shape !== "sphere" && <Edges color={selected ? "#ffffff" : "#94a3b8"} />}
      </mesh>
      <Label
        lines={
          (selected || hover) && block.name !== block.title ? [block.name, block.title] : [block.name]
        }
        position={
          slab
            ? [-block.width / 2 + 1.5, block.height, block.depth / 2 - 0.4]
            : [0, block.height / 2 + 0.8, 0]
        }
      />
    </group>
  );
}

/** One connection: an arc with a dot travelling from caller to callee. */
function LinkArc({ link, selected, still }: { link: Link; selected: boolean; still: boolean }) {
  const curve = useMemo(() => {
    const from = new Vector3(...link.from);
    const to = new Vector3(...link.to);
    const middle = from.clone().add(to).multiplyScalar(0.5);
    middle.y = Math.max(from.y, to.y) + 1 + from.distanceTo(to) * 0.15;
    return new QuadraticBezierCurve3(from, middle, to);
  }, [link]);
  const points = useMemo(() => curve.getPoints(32), [curve]);
  const dot = useRef<Mesh>(null);
  useFrame(({ clock }) => {
    if (dot.current) curve.getPoint(still ? 0.8 : (clock.elapsedTime * 0.35) % 1, dot.current.position);
  });
  const colour = link.public ? "#fb923c" : "#94a3b8";
  return (
    <>
      <Line points={points} color={selected ? "#ffffff" : colour} lineWidth={selected ? 3 : 1.5} />
      <mesh ref={dot}>
        <sphereGeometry args={[0.18, 12, 8]} />
        <meshBasicMaterial color={link.public ? "#fdba74" : "#e2e8f0"} />
      </mesh>
    </>
  );
}

const hasWebGL = () => {
  try {
    return Boolean(document.createElement("canvas").getContext("webgl2"));
  } catch {
    return false;
  }
};

export default function Scene3D({
  nodes,
  edges,
  findings,
  selectedNode,
  selectedEdge,
  onSelectNode,
}: {
  nodes: CanvasNode[];
  edges: FlowEdge[];
  findings: { node_id: string | null; severity: Severity }[];
  selectedNode: string | null;
  selectedEdge: string | null;
  onSelectNode: (id: string | null) => void;
}) {
  const scene = useMemo(() => buildScene(nodes, edges, findings), [nodes, edges, findings]);
  const [supported] = useState(hasWebGL);
  const [still] = useState(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const focus = scene.blocks.find((b) => b.id === selectedNode);
  const target: [number, number, number] = focus ? [focus.x, focus.y, focus.z] : scene.centre;
  const [cx, , cz] = scene.centre;
  const r = scene.radius;

  return (
    <div role="region" aria-label="3D view" className="flex h-full bg-slate-950">
      <ul
        aria-label="Components in the 3D view"
        className="w-40 shrink-0 overflow-y-auto border-r bg-white p-1 text-xs"
      >
        {scene.blocks.map((b) => (
          <li key={b.id}>
            <button
              className={`w-full truncate rounded px-2 py-1 text-left hover:bg-slate-100 ${b.id === selectedNode ? "bg-blue-100 font-semibold" : ""}`}
              aria-pressed={b.id === selectedNode}
              onClick={() => onSelectNode(b.id)}
            >
              {b.name}
              {b.severity ? ` (${b.severity})` : ""}
            </button>
          </li>
        ))}
      </ul>
      <div className="relative min-w-0 flex-1">
      {supported ? (
        <Canvas
          camera={{ fov: 45 }}
          onPointerMissed={() => onSelectNode(null)}
          aria-hidden="true"
        >
          <Fit centre={scene.centre} radius={r} />
          <ambientLight intensity={0.9} />
          <directionalLight position={[cx + r, r * 2, cz + r]} intensity={1.8} />
          <gridHelper args={[r * 4, 40, "#334155", "#1e293b"]} position={[cx, -0.02, cz]} />
          {scene.blocks.map((b) => (
            <BlockMesh key={b.id} block={b} selected={b.id === selectedNode} onSelect={onSelectNode} />
          ))}
          {scene.links.map((l) => (
            <LinkArc key={l.id} link={l} selected={l.id === selectedEdge} still={still} />
          ))}
          <OrbitControls makeDefault target={target} enableDamping maxPolarAngle={Math.PI / 2.05} />
        </Canvas>
      ) : (
        <p className="p-6 text-sm text-white">
          This browser cannot draw 3D (WebGL 2 is unavailable). The component list still works,
          and the 2D view shows the whole design.
        </p>
      )}
      <div className="absolute bottom-2 left-2 flex flex-wrap gap-3 rounded bg-white/95 px-2 py-1 text-xs">
        {LEGEND.map(([label, colour]) => (
          <span key={label} className="flex items-center gap-1">
            <span className="inline-block h-2 w-2 rounded-sm" style={{ background: colour }} />
            {label}
          </span>
        ))}
        <span className="text-slate-500">Drag to orbit, scroll to zoom, right-drag to pan.</span>
      </div>
      </div>
    </div>
  );
}
