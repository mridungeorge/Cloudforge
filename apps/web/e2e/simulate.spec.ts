// The simulate panel traces a path, drills a failure and moves cost with load (FR-12).
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

const golden = path.resolve(import.meta.dirname, "../../api/tests/golden/three_tier.json");

test("trace, fail and load the three-tier design", async ({ page }) => {
  const signed = await page.request.post("/api/v1/auth/signup", {
    data: { email: "simulate@example.com", password: "a long enough password" },
  });
  expect(signed.status()).toBe(201);
  const ir = JSON.parse(readFileSync(golden, "utf-8"));
  const created = await page.request.post("/api/v1/projects", { data: { name: "sim", ir } });
  const { id } = await created.json();
  await page.goto(`/p/${id}`);

  await page.getByRole("button", { name: "Improve", exact: true }).click();
  await page.getByRole("button", { name: "Simulate traffic and failures" }).click();
  const panel = page.getByRole("region", { name: "Simulate" });
  await expect(panel.getByTestId("sim-hops")).toContainText("path survives");
  await expect(page.locator('[data-trace="on"]').first()).toBeVisible();

  const hops = panel.getByTestId("sim-hops").locator("li[data-node]");
  const last = (await hops.last().getAttribute("data-node"))!;
  await panel.getByTestId(`fail-${last}`).check();
  await expect(panel.getByTestId("sim-hops")).toContainText("path is down");
  await expect(page.locator('[data-trace="failed"]').first()).toBeVisible();

  const monthly = panel.getByText(/^Monthly:/);
  const before = await monthly.innerText();
  await panel.getByLabel(/Traffic/).fill("5");
  await expect(monthly).not.toHaveText(before);
  await page.screenshot({ path: "test-results/simulate.png" });
});
