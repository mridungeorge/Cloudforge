"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

/** A labelled group of commands: a dropdown on wide screens, and a plain list inside the phone's Tools panel. */
export function Menu({ label, children }: { label: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const id = `menu-${label.toLowerCase().replaceAll(" ", "-")}`;

  useEffect(() => {
    if (!open) return;
    const outside = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    const escape = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  return (
    <div ref={root} className="relative">
      <button
        type="button"
        ref={button}
        className="btn max-md:hidden"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen(!open)}
      >
        {label} <span aria-hidden="true">▾</span>
      </button>
      <p className="mb-1 text-xs text-slate-500 md:hidden">{label}</p>
      <div
        id={id}
        className={`flex flex-wrap gap-2 md:absolute md:top-full md:right-0 md:z-30 md:mt-1 md:w-80 md:flex-col md:rounded-lg md:border md:bg-white md:p-3 md:shadow-lg ${
          open ? "" : "md:hidden"
        }`}
        onClick={(e) => {
          // A command closes the menu; the export controls keep it open to show their result.
          const hit = (e.target as HTMLElement).closest("button, a");
          if (hit && !hit.closest("[data-keep-open]")) setOpen(false);
        }}
      >
        {children}
      </div>
    </div>
  );
}
