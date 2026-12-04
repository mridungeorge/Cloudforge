// The provider lens and the compare view show the same design on each cloud (FR-07, FR-08).
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

const golden = path.resolve(import.meta.dirname, "../../api/tests/golden/three_tier.json");

async function signUp(page: import("@playwright/test").Page, email: string) {
  const response = await page.request.post("/api/v1/auth/signup", {
    data: { email, password: "a long enough password" },
  });
  expect(response.status()).toBe(201);
}

test("switching clouds relabels the canvas and changes the figures", async ({ page }) => {
  await signUp(page, "lens@example.com");
  const ir = JSON.parse(readFileSync(golden, "utf-8"));
  const created = await page.request.post("/api/v1/projects", { data: { name: "lens", ir } });
  const { id } = await created.json();
  await page.goto(`/p/${id}`);

  const balancer = page.locator('.react-flow__node[data-id="alb"]');
  const summary = page.getByTestId("summary");
  await expect(balancer).toContainText("Application Load Balancer");
  // A design saved without positions is laid out, not stacked.
  const first = (await balancer.boundingBox())!;
  const second = (await page.locator('.react-flow__node[data-id="web"]').boundingBox())!;
  expect(
    first.x + first.width <= second.x ||
      second.x + second.width <= first.x ||
      first.y + first.height <= second.y ||
      second.y + second.height <= first.y,
  ).toBe(true);
  await expect(summary).toContainText("a month");
  const aws = await summary.innerText();

  await page.getByText("Azure", { exact: true }).click();
  await expect(balancer).toContainText("Application Gateway");
  await expect(summary).toContainText("Azure");
  await expect(summary).toContainText("a month");
  expect(await summary.innerText()).not.toEqual(aws);

  await page.getByRole("button", { name: "Compare", exact: true }).click();
  await expect(page.getByTestId("compare-aws")).toContainText("A month, on demand");
  await expect(page.getByTestId("compare-azure")).toContainText("A month, on demand");
  await expect(page.getByTestId("compare-gcp")).toContainText("Cloud Billing API key");
  // Google Cloud has SLA figures, so its column shows availability without prices.
  await expect(page.getByTestId("compare-gcp")).toContainText("99.820%");
  await page.screenshot({ path: "test-results/compare.png" });

  await page.getByRole("button", { name: "Close" }).click();
  await page.getByText("Google Cloud", { exact: true }).click();
  await expect(summary).toContainText("Cloud Billing API key");
  await expect(summary).toContainText("Availability 99.");
  // Google Cloud has no prices yet, but its Terraform can be exported.
  await expect(page.getByRole("button", { name: "Export Terraform" })).toBeEnabled();
});
