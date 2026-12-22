// Every service the clouds list, beyond the kinds the engines fully support.
import type { Cloud, Kind, ProviderService, ProviderServices } from "./api";

export const PROVIDER_SERVICE = "provider_service";

/** Something the palette can add: a supported kind, or one provider's service. */
export interface Part {
  kind: string;
  title: string;
  service?: { cloud: Cloud; id: string };
}

/** Choosing a service a supported kind already deploys adds that kind, with its price. */
export function partFor(service: ProviderService, cloud: Cloud): Part {
  if (service.kind) return { kind: service.kind, title: service.name };
  return { kind: PROVIDER_SERVICE, title: service.name, service: { cloud, id: service.id } };
}

export function searchServices(kinds: Kind[], services: ProviderService[], cloud: Cloud, query: string) {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const has = (...texts: string[]) => {
    const text = texts.join(" ").toLowerCase();
    return words.every((w) => text.includes(w));
  };
  const byName = services.filter((s) => has(s.name));
  return {
    kinds: kinds.filter((k) => has(k.title, k.clouds[cloud].service)),
    // A service named by the words comes before one that only sits in a matching category.
    services: [...byName, ...services.filter((s) => !has(s.name) && has(s.name, s.category))],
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
