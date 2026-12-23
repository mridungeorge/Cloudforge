// Every service the clouds list, beyond the kinds the engines fully support.
import type { Cloud, Kind, Need, ProviderService, ProviderServices } from "./api";

export const PROVIDER_SERVICE = "provider_service";

/** Something the palette can add: a supported kind, or one provider's service. */
export interface Part {
  kind: string;
  title: string;
  /** The service on the cloud it was picked from, and its closest match on the others. */
  service?: { cloud: Cloud; id: string; also?: Partial<Record<Cloud, string>> };
}

/** Choosing a service a supported kind already deploys adds that kind, with its price. */
export function partFor(service: ProviderService, cloud: Cloud, needs: Need[] = []): Part {
  if (service.kind) return { kind: service.kind, title: service.name };
  // The first need this service is the closest answer to, else any need it helps with.
  const need = needs.find((n) => n[cloud][0] === service.id) ?? needs.find((n) => n[cloud].includes(service.id));
  const also: Partial<Record<Cloud, string>> = {};
  for (const other of ["aws", "azure", "gcp"] as const) {
    if (need && other !== cloud && need[other][0]) also[other] = need[other][0];
  }
  return { kind: PROVIDER_SERVICE, title: service.name, service: { cloud, id: service.id, also } };
}

export function searchServices(kinds: Kind[], services: ProviderService[], cloud: Cloud, query: string, needs: Need[] = []) {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const has = (...texts: string[]) => {
    const text = texts.join(" ").toLowerCase();
    return words.every((w) => text.includes(w));
  };
  const met = new Set(needs.filter((n) => has(n.title, n.what)).flatMap((n) => n[cloud]));
  // The name, then a short or earlier name, then what it is for, then what it says or where it is listed.
  const rank = (s: ProviderService) => {
    if (has(s.name)) return 0;
    if (has(s.name, ...s.aliases)) return 1;
    if (met.has(s.id)) return 2;
    return has(s.name, ...s.aliases, s.summary, s.category) ? 3 : 4;
  };
  return {
    kinds: kinds.filter((k) => has(k.title, k.clouds[cloud].service)),
    services: services
      .map((s) => ({ s, r: rank(s) }))
      .filter(({ r }) => r < 4)
      .sort((x, y) => x.r - y.r)
      .map(({ s }) => s),
  };
}

/** What a provider service node is on one cloud, for its label. */
export function serviceName(
  props: Record<string, unknown> | undefined,
  cloud: Cloud,
  services: ProviderServices | null,
): string {
  const chosen = props?.[cloud];
  if (!chosen) return "No service chosen for this cloud";
  return services?.[cloud].find((s) => s.id === chosen)?.name ?? String(chosen);
}
