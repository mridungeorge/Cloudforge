"use client";

import { useMemo, useState, type PointerEvent } from "react";
import { CLOUD_NAMES, type Catalog, type Cloud, type Need, type ProviderService } from "@/lib/api";
import { PROVIDER_SERVICE, partFor, searchServices, type Part } from "@/lib/services";

export const DRAG_TYPE = "application/cloudforge-kind";
export type DragPhase = "start" | "move" | "end" | "cancel";

interface Props {
  catalog: Catalog;
  services: ProviderService[];
  needs: Need[];
  cloud: Cloud;
  onAdd: (part: Part) => void;
  /** A mouse drag starts with the part and ends with null. */
  onDrag: (part: Part | null) => void;
  /** A touch drag by a part's grip. */
  onCarry: (phase: DragPhase, part: Part, event: PointerEvent) => void;
}

function PartButton({ part, note, about, serviceId, onAdd, onDrag, onCarry }: { part: Part; note?: string; about?: string; serviceId?: string } & Pick<Props, "onAdd" | "onDrag" | "onCarry">) {
  return (
    <div className="mb-1 flex max-md:mb-0">
      <button
        type="button"
        className="btn block w-full min-w-0 cursor-grab whitespace-normal text-left max-md:min-h-11 max-md:rounded-r-none"
        draggable
        data-kind={serviceId ? undefined : part.kind}
        data-service={serviceId}
        onDragStart={(e) => {
          e.dataTransfer.setData(DRAG_TYPE, part.kind);
          e.dataTransfer.effectAllowed = "copy";
          onDrag(part);
        }}
        onDragEnd={() => onDrag(null)}
        onClick={(e) => {
          // detail 0 means the click came from the keyboard; a touch screen has no drag.
          if (e.detail === 0 || matchMedia("(pointer: coarse)").matches) onAdd(part);
        }}
        onDoubleClick={() => onAdd(part)}
        title={about || undefined}
      >
        {part.title}
        {about && <span className="mt-0.5 line-clamp-2 text-xs text-slate-500">{about}</span>}
        {note && <span className="block text-xs text-slate-500">{note}</span>}
      </button>
      {/* Touch drag: a dedicated handle, so the rest of the sheet still scrolls. Tapping the part is the
          one-tap and keyboard alternative. */}
      <span
        aria-hidden="true"
        className="btn flex w-9 shrink-0 cursor-grab touch-none items-center justify-center rounded-l-none border-l-0 px-0 select-none md:hidden"
        onPointerDown={(e) => {
          if (e.button !== 0) return;
          e.currentTarget.setPointerCapture(e.pointerId);
          onCarry("start", part, e);
        }}
        onPointerMove={(e) => {
          if (e.currentTarget.hasPointerCapture(e.pointerId)) onCarry("move", part, e);
        }}
        onPointerUp={(e) => onCarry("end", part, e)}
        onLostPointerCapture={(e) => onCarry("cancel", part, e)}
      >
        <svg width="12" height="16" viewBox="0 0 12 16" fill="currentColor" className="text-slate-500">
          <circle cx="3" cy="3" r="1.5" /><circle cx="9" cy="3" r="1.5" />
          <circle cx="3" cy="8" r="1.5" /><circle cx="9" cy="8" r="1.5" />
          <circle cx="3" cy="13" r="1.5" /><circle cx="9" cy="13" r="1.5" />
        </svg>
      </span>
    </div>
  );
}

const GRID = "max-md:grid max-md:grid-cols-2 max-md:gap-2";
const HEADING = "mb-1 text-xs font-semibold text-slate-600 first-letter:uppercase";

/** The parts a design is built from: the ones the engines fully support, then every other service
 * the selected cloud lists. */
export function Palette({ catalog, services, needs, cloud, ...actions }: Props) {
  const [query, setQuery] = useState("");
  const kinds = useMemo(() => catalog.kinds.filter((k) => k.kind !== PROVIDER_SERVICE), [catalog]);
  const found = useMemo(() => searchServices(kinds, services, cloud, query, needs), [kinds, services, cloud, query, needs]);
  const categories = [...new Set(services.map((s) => s.category))];
  const groups = [...new Set(kinds.map((k) => k.group))];
  const titles = useMemo(() => new Map(kinds.map((k) => [k.kind, k.title])), [kinds]);
  const listed = (s: ProviderService) => (
    <PartButton
      key={s.id}
      part={partFor(s, cloud, needs)}
      about={s.summary}
      serviceId={s.id}
      note={s.kind ? `Adds ${titles.get(s.kind)}, priced` : undefined}
      {...actions}
    />
  );

  return (
    <>
      <p className="mb-2 text-xs text-slate-500">
        <span className="max-md:hidden">Drag onto the canvas, or press Enter.</span>
        <span className="md:hidden">Tap a part to add it, or drag it by its handle onto the diagram.</span>
      </p>
      <input
        type="search"
        className="field mb-3"
        aria-label={`Search ${CLOUD_NAMES[cloud]} services`}
        placeholder="Name or need, e.g. data warehouse"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      {query.trim() ? (
        <div data-testid="service-results">
          <p role="status" className="mb-1 text-xs text-slate-500">
            {found.kinds.length + found.services.length} found
          </p>
          <div className={GRID}>
            {found.kinds.map((k) => (
              <PartButton key={k.kind} part={{ kind: k.kind, title: k.title }} note="Priced and exported" {...actions} />
            ))}
            {found.services.map(listed)}
          </div>
        </div>
      ) : (
        <>
          {groups.map((group) => (
            <div key={group} className="mb-3">
              <h2 className={HEADING}>{group}</h2>
              <div className={GRID}>
                {kinds
                  .filter((k) => k.group === group)
                  .map((k) => (
                    <PartButton key={k.kind} part={{ kind: k.kind, title: k.title }} {...actions} />
                  ))}
              </div>
            </div>
          ))}
          {services.length > 0 && (
            <section aria-labelledby="all-services" className="border-t pt-3">
              <h2 id="all-services" className="text-sm font-semibold">
                More {CLOUD_NAMES[cloud]} services ({services.length})
              </h2>
              <p className="mb-2 text-xs text-slate-500">Place and connect any of these. They have no price or Terraform yet unless marked.</p>
              <details className="mb-1" open>
                <summary className="cursor-pointer py-1 text-xs font-semibold text-slate-600 max-md:min-h-11 max-md:py-3">
                  Find by what you need
                </summary>
                <div className="flex flex-wrap gap-1 pb-2">
                  {needs
                    .filter((n) => n[cloud].length > 0)
                    .map((n) => (
                      <button key={n.id} type="button" className="btn text-xs" title={n.what} onClick={() => setQuery(n.title)}>
                        {n.title}
                      </button>
                    ))}
                </div>
              </details>
              {categories.map((category) => {
                const inside = services.filter((s) => s.category === category);
                return (
                  <details key={category} className="mb-1">
                    <summary className="cursor-pointer py-1 text-xs font-semibold text-slate-600 max-md:min-h-11 max-md:py-3">
                      {category} ({inside.length})
                    </summary>
                    <div className={GRID}>{inside.map(listed)}</div>
                  </details>
                );
              })}
            </section>
          )}
        </>
      )}
    </>
  );
}
