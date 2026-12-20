"use client";

import { useId, useRef, type KeyboardEvent, type ReactNode } from "react";

// WAI-ARIA tabs with selection following focus. Arrow keys, Home and End move between tabs; only
// the selected tab is in the Tab order. Hidden panels are not rendered, so they cost nothing.
export function Tabs({
  label,
  tabs,
  selected,
  onSelect,
  children,
}: {
  label: string;
  tabs: { id: string; title: string }[];
  selected: string;
  onSelect: (id: string) => void;
  children: ReactNode;
}) {
  const base = useId();
  const list = useRef<HTMLDivElement>(null);

  const move = (event: KeyboardEvent) => {
    const at = tabs.findIndex((t) => t.id === selected);
    const to =
      event.key === "ArrowRight"
        ? (at + 1) % tabs.length
        : event.key === "ArrowLeft"
          ? (at - 1 + tabs.length) % tabs.length
          : event.key === "Home"
            ? 0
            : event.key === "End"
              ? tabs.length - 1
              : -1;
    if (to === -1) return;
    event.preventDefault();
    onSelect(tabs[to].id);
    list.current?.querySelectorAll<HTMLButtonElement>("[role=tab]")[to]?.focus();
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div
        ref={list}
        role="tablist"
        aria-label={label}
        className="flex shrink-0 overflow-x-auto border-b"
        onKeyDown={move}
      >
        {tabs.map((t) => (
          <button
            key={t.id}
            id={`${base}-${t.id}`}
            type="button"
            role="tab"
            aria-selected={t.id === selected}
            tabIndex={t.id === selected ? 0 : -1}
            className="ai-tab flex-none px-3 py-2 text-sm"
            onClick={() => onSelect(t.id)}
          >
            {t.title}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        aria-labelledby={`${base}-${selected}`}
        tabIndex={0}
        className="min-h-0 flex-1 overflow-y-auto"
      >
        <div className="space-y-3 p-3 text-sm">{children}</div>
      </div>
    </div>
  );
}
