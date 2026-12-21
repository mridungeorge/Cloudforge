import { LINES, STATIONS, ZONES } from "@/lib/landing";

/** The sample design as a metro map. The landing page animates it; elsewhere it is still. */
export function MetroMap() {
  return (
    <svg
      id="lp-map"
      className="metro-map"
      viewBox="0 0 1000 540"
      role="img"
      aria-label="The sample design as a metro map: traffic runs from the internet through DNS, CDN and WAF in the public subnet, to the load balancer and web servers in the app subnet, to the database and cache in the data subnet. Storage, backups, monitoring, NAT egress and firewall rules sit on the platform line."
    >
      {ZONES.map((z) => (
        <g key={z.label}>
          <rect x="110" y={z.y} width="880" height={z.h} rx="14" fill={z.colour} fillOpacity=".08" />
          <text className="zone-l" x="976" y={z.y + 26} textAnchor="end">
            {z.label}
          </text>
        </g>
      ))}
      {LINES.map((l) => (
        <path key={`ghost-${l.d}`} d={l.d} fill="none" stroke={l.colour} strokeOpacity=".14"
          strokeWidth="16" strokeLinecap="round" strokeLinejoin="round" />
      ))}
      {LINES.map((l) => (
        <path key={l.d} className="ln" d={l.d} fill="none" stroke={l.colour} strokeWidth="16"
          strokeLinecap="round" strokeLinejoin="round" />
      ))}
      {STATIONS.filter((s) => s.flagged).map((s) => (
        <circle key={`flag-${s.id}`} className={`flag${s.minor ? " minor" : ""}`} cx={s.x} cy={s.y} r="26" />
      ))}
      {STATIONS.map((s) => (
        <g key={s.id} className={`st${s.minor ? " minor" : ""}`} data-line={s.line} data-id={s.id}>
          <circle cx={s.x} cy={s.y} r={s.end ? 14 : 11} />
          <text x={s.x} y={s.above ? s.y - 26 : s.y + 42} textAnchor="middle">
            {s.name}
          </text>
        </g>
      ))}
    </svg>
  );
}
