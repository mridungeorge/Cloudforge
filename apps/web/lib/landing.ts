// The landing page's map and figures. Numbers come from landing-figures.json, which
// `python tasks.py snapshots` writes from the engines; nothing here is typed by hand.

export type Figures = {
  design: string;
  catalog_version: string;
  currency: string;
  prices_fetched: string | null;
  parts: number;
  target_pct: string;
  clouds: Partial<
    Record<
      string,
      {
        region: string;
        on_demand: string;
        reserved_3y: string;
        /** Share of the on-demand bill that has a commitment price; 0 means none is loaded. */
        committed_share_pct?: string;
        low: string;
        high: string;
        availability_pct: string;
        meets_target: boolean;
      }
    >
  >;
  findings: {
    high: number;
    medium: number;
    low: number;
    top: { severity: string; title: string }[];
  };
  ai: {
    catalog_version: string;
    kinds: number;
    lenses: string[];
    rules: number;
    patterns: number;
    profiles: number;
    principles: number;
    sample: {
      design: string;
      lens: string;
      parts: number;
      priced_monthly_usd: string;
      complete: boolean;
      unpriced: number;
      budget_usd: string | null;
      findings: Figures["findings"];
    };
  };
};

/** "A, B, C and D" */
export function listOf(items: string[]): string {
  return items.length < 2 ? (items[0] ?? "") : `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`;
}

export function money(value: string | number): string {
  return `$${Number(value).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

const HOURS_PER_MONTH = 730;

/** Time down in a 730-hour month at this availability, in plain words. */
export function downtime(pct: string): string {
  const minutes = ((100 - Number(pct)) / 100) * HOURS_PER_MONTH * 60;
  return minutes >= 90 ? `about ${Math.round(minutes / 60)} hours` : `${Math.round(minutes)} minutes`;
}

/** Position on the meter, which runs from 99% to 100%. */
export function meterPct(pct: string): number {
  return Math.min(100, Math.max(0, (Number(pct) - 99) * 100));
}

const NAMES: Record<string, string> = { aws: "AWS", azure: "Azure", gcp: "Google Cloud" };
const REGIONS: Record<string, string> = {
  "ap-southeast-2": "Sydney",
  australiaeast: "Australia East",
  "australia-southeast1": "Sydney",
};

export type CloudRow = {
  cloud: string;
  label: string;
  total: string | null;
  to: number;
  width: number;
  note: string;
};

export function CLOUD_ROWS(f: Figures): CloudRow[] {
  const most = Math.max(...Object.values(f.clouds).map((c) => Number(c?.on_demand ?? 0)));
  return ["aws", "azure", "gcp"].map((cloud) => {
    const c = f.clouds[cloud];
    if (!c) {
      return { cloud, label: NAMES[cloud], total: null, to: 0, width: 0, note: "Price data pending" };
    }
    return {
      cloud,
      label: `${NAMES[cloud]}, ${REGIONS[c.region] ?? c.region}`,
      total: money(c.on_demand),
      to: Number(c.on_demand),
      width: Math.round((Number(c.on_demand) / most) * 100),
      note: `Range ${money(c.low)} to ${money(c.high)}. ${commitmentNote(c.reserved_3y, c.committed_share_pct)}`,
    };
  });
}

/** A commitment total only means something for the share of the bill that can be committed. */
export function commitmentNote(reserved: string, share: string | undefined): string {
  if (share === "0") return "No commitment prices are loaded for these services yet.";
  if (share === undefined || share === "100") return `${money(reserved)} a month on a 3-year commitment.`;
  return `${money(reserved)} a month on a 3-year commitment, which covers ${share}% of the bill.`;
}

export const LINES = [
  { d: "M50,110 H410 L510,210", colour: "var(--lp-red)" },
  { d: "M510,210 H700 L800,310", colour: "var(--lp-blue)" },
  { d: "M800,310 H930", colour: "var(--lp-amber)" },
  { d: "M70,470 H900", colour: "var(--lp-ink)" },
];

export const ZONES = [
  { y: 60, h: 100, colour: "var(--lp-red)", label: "Public subnet" },
  { y: 165, h: 95, colour: "var(--lp-blue)", label: "App subnet, 3 zones" },
  { y: 265, h: 95, colour: "var(--lp-amber)", label: "Data subnet" },
  { y: 420, h: 100, colour: "var(--lp-ink)", label: "Platform" },
];

export type Station = {
  id: string;
  name: string;
  x: number;
  y: number;
  line: number;
  above?: boolean;
  end?: boolean;
  minor?: boolean;
  flagged?: boolean;
};

export const STATIONS: Station[] = [
  { id: "internet", name: "Internet", x: 50, y: 110, line: 0, above: true, end: true },
  { id: "dns", name: "DNS", x: 170, y: 110, line: 0, above: true },
  { id: "cdn", name: "CDN", x: 290, y: 110, line: 0, above: true },
  { id: "waf", name: "WAF", x: 410, y: 110, line: 0, above: true },
  { id: "alb", name: "Load balancer", x: 560, y: 210, line: 1 },
  { id: "web", name: "Web servers", x: 680, y: 210, line: 1, above: true },
  { id: "db", name: "Database", x: 820, y: 310, line: 2, flagged: true },
  { id: "cache", name: "Cache", x: 920, y: 310, line: 2, end: true },
  { id: "assets", name: "Object storage", x: 110, y: 470, line: 3 },
  { id: "backups", name: "Backups", x: 290, y: 470, line: 3, minor: true, flagged: true },
  { id: "monitoring", name: "Monitoring", x: 470, y: 470, line: 3, minor: true },
  { id: "nat", name: "NAT egress", x: 650, y: 470, line: 3, minor: true },
  { id: "firewall", name: "Firewall rules", x: 830, y: 470, line: 3, minor: true },
];
