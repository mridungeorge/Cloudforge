// Small helpers for animation that explains a change. Every figure shown comes from the engines.

/** A decimal string from the engines ("745.37") as whole cents, so differences are exact. */
export function toCents(amount: string): bigint | null {
  const match = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(amount.trim());
  if (!match) return null;
  const cents = BigInt(match[2]) * 100n + BigInt((match[3] ?? "").padEnd(2, "0"));
  return match[1] ? -cents : cents;
}

function grouped(cents: bigint): string {
  const whole = (cents / 100n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${whole}.${(cents % 100n).toString().padStart(2, "0")}`;
}

/** "+42.10" or "−42.10" (a real minus sign) between two totals, or null when unchanged. */
export function costChange(before: string, after: string): string | null {
  const a = toCents(before);
  const b = toCents(after);
  if (a === null || b === null || a === b) return null;
  const diff = b - a;
  return `${diff > 0n ? "+" : "−"}${grouped(diff < 0n ? -diff : diff)}`;
}

/** An in-between value of a tween, written like the engine's figures. */
export function formatAmount(value: number): string {
  return value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches;
}
