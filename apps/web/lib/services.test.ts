import { describe, expect, it } from "vitest";
import type { Kind, ProviderService } from "./api";
import { PROVIDER_SERVICE, partFor, searchServices, serviceName } from "./services";

const service = (id: string, name: string, category: string, kind: string | null = null): ProviderService => ({
  id, name, category, kind, url: "https://example.com", aliases: [], summary: "",
});
const S3 = service("s3", "Amazon S3", "Storage", "object_storage");
const REDSHIFT = service("redshift", "Amazon Redshift", "Analytics");
const ATHENA = service("athena", "Amazon Athena", "Analytics");
const KIND = {
  kind: "object_storage", title: "Object storage",
  clouds: { aws: { service: "S3" }, azure: { service: "Blob Storage" }, gcp: { service: "Cloud Storage" } },
} as Kind;

describe("provider services", () => {
  it("adds the supported kind when one deploys the service", () => {
    expect(partFor(S3, "aws")).toEqual({ kind: "object_storage", title: "Amazon S3" });
    expect(partFor(REDSHIFT, "aws")).toEqual({
      kind: PROVIDER_SERVICE, title: "Amazon Redshift", service: { cloud: "aws", id: "redshift", also: {} },
    });
  });

  it("finds by name first, then by category, and needs every word", () => {
    const all = [ATHENA, S3, REDSHIFT];
    expect(searchServices([KIND], all, "aws", "redshift").services).toEqual([REDSHIFT]);
    expect(searchServices([KIND], all, "aws", "analytics").services).toEqual([ATHENA, REDSHIFT]);
    expect(searchServices([KIND], all, "azure", "blob").kinds).toEqual([KIND]);
    expect(searchServices([KIND], all, "aws", "amazon nothing").services).toEqual([]);
  });

  it("finds a service by the short or earlier name people type", () => {
    const ecr = { ...service("ecr", "Amazon Elastic Container Registry", "Containers"), aliases: ["ECR"] };
    const bus = { ...service("bus", "Service Bus", "Integration"), aliases: ["Azure Service Bus"] };
    expect(searchServices([], [ATHENA, ecr], "aws", "ecr").services).toEqual([ecr]);
    expect(searchServices([], [bus], "azure", "azure service bus").services).toEqual([bus]);
  });

  it("finds a service by what it is for, and fills in the match on the other clouds", () => {
    const need = { id: "w", title: "Data warehouse", what: "Run reports.", aws: ["redshift"], azure: ["fabric"], gcp: [] };
    expect(searchServices([], [ATHENA, REDSHIFT], "aws", "warehouse", [need]).services).toEqual([REDSHIFT]);
    expect(partFor(REDSHIFT, "aws", [need]).service).toEqual({ cloud: "aws", id: "redshift", also: { azure: "fabric" } });
  });

  it("names the service on the selected cloud and says when none is chosen", () => {
    const lists = { aws: [REDSHIFT], azure: [], gcp: [] };
    expect(serviceName({ aws: "redshift" }, "aws", lists)).toBe("Amazon Redshift");
    expect(serviceName({ aws: "redshift" }, "azure", lists)).toBe("No service chosen for this cloud");
  });
});
