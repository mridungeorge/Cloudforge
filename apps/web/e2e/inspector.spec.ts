// Inspector tabs: properties, usage, cost, availability, findings and generated code (section 7).
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

const golden = path.resolve(import.meta.dirname, "../../api/tests/golden/three_tier.json");

test("each inspector tab shows the selected component", async ({ page }) => {
  const signed = await page.request.post("/api/v1/auth/signup", {
    data: { email: "inspector-tabs@example.com", password: "a long enough password" },
  });
  expect(signed.status()).toBe(201);
  const ir = JSON.parse(readFileSync(golden, "utf-8"));
  const created = await page.request.post("/api/v1/projects", { data: { name: "tabs", ir } });
  const { id } = await created.json();
  await page.goto(`/p/${id}`);
  await expect(page.getByTestId("summary")).toContainText("a month");
  await page.locator('.react-flow__node[data-id="db"]').click();

  const inspector = page.getByRole("complementary", { name: "Inspector" });
  const panel = inspector.getByRole("tabpanel");
  await expect(inspector.getByRole("tab", { name: "Properties" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(panel.getByLabel("Name")).toHaveValue("Orders");

  await inspector.getByRole("tab", { name: "Usage" }).click();
  await expect(panel).toContainText("Usage assumptions");

  await inspector.getByRole("tab", { name: "Cost" }).click();
  await expect(panel).toContainText("USD");

  await inspector.getByRole("tab", { name: "Availability" }).click();
  await expect(panel).toContainText("SLA");

  await inspector.getByRole("tab", { name: "Findings" }).click();
  await expect(panel).not.toBeEmpty();

  await inspector.getByRole("tab", { name: "Code" }).click();
  await expect(page.getByTestId("code-preview")).toContainText("ir node: db");
  await expect(page.getByTestId("code-preview")).toContainText("infra/envs/prod/locals.tf");
});
