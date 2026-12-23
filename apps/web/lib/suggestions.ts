// What a suggested change does to the design's figures, in words.
import type { DesignFigures } from "./api";

export interface Difference {
  text: string;
  /** null: no difference that is better or worse. */
  better: boolean | null;
}

export function compareFigures(now: DesignFigures, after: DesignFigures, currency: string | null): Difference[] {
  const found: Difference[] = [];
  if (now.monthly === null || after.monthly === null) {
    found.push({ text: "No price here yet", better: null });
  } else {
    const change = Number(after.monthly) - Number(now.monthly);
    found.push(
      Math.abs(change) < 0.005
        ? { text: "Same cost", better: null }
        : { text: `${currency} ${Math.abs(change).toFixed(2)} a month ${change > 0 ? "more" : "less"}`, better: change < 0 },
    );
  }
  if (now.availability_pct !== null && after.availability_pct !== null) {
    const [a, b] = [Number(now.availability_pct), Number(after.availability_pct)];
    found.push(
      a === b ? { text: `Availability stays ${b}%`, better: null } : { text: `Availability ${a}% to ${b}%`, better: b > a },
    );
  }
  const count = (f: DesignFigures) => f.high + f.medium + f.low;
  const gone = count(now) - count(after);
  if (gone !== 0) {
    const n = Math.abs(gone);
    found.push({ text: `${n} ${n === 1 ? "finding" : "findings"} ${gone > 0 ? "fewer" : "more"}`, better: gone > 0 });
  }
  return found;
}
