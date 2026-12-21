"use client";

// A total that counts from its previous value to the new one, so an edit's effect on cost is
// seen as a change. Both ends are the engines' figures; only the frames between are drawn.
import { gsap } from "gsap";
import { useLayoutEffect, useRef } from "react";
import { formatAmount, prefersReducedMotion } from "@/lib/motion";

export function TweenedAmount({ value, from }: { value: string; from: string | null }) {
  const ref = useRef<HTMLSpanElement>(null);

  useLayoutEffect(() => {
    const el = ref.current;
    const start = from === null ? NaN : Number(from);
    const end = Number(value);
    if (!el || !Number.isFinite(start) || !Number.isFinite(end) || start === end) return;
    if (prefersReducedMotion()) return;
    const shown = { v: start };
    el.textContent = formatAmount(start);
    const tween = gsap.to(shown, {
      v: end,
      duration: 0.4,
      ease: "power3.out",
      onUpdate: () => {
        el.textContent = formatAmount(shown.v);
      },
      onComplete: () => {
        el.textContent = value; // end on the engine's own string, not a rounded float
      },
    });
    return () => {
      tween.kill();
      el.textContent = value;
    };
  }, [value, from]);

  // Screen readers get the final figure once, not every frame.
  return (
    <>
      <span ref={ref} aria-hidden="true" className="tabular-nums">
        {value}
      </span>
      <span className="sr-only">{value}</span>
    </>
  );
}
