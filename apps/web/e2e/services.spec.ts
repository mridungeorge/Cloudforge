// Every service a cloud lists can be found, placed and matched on the other clouds (Decision 244).
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

const golden = path.resolve(import.meta.dirname, "../../api/tests/golden/three_tier.json");

test("find a provider service, drag it in, and see what is missing", async ({ page }) => {
  const signup = await page.request.post("/api/v1/auth/signup", {
    data: { email: "services@example.com", password: "a long enough password" },
  });
  expect(signup.status()).toBe(201);
  const ir = JSON.parse(readFileSync(golden, "utf-8"));
  const { id } = await (await page.request.post("/api/v1/projects", { data: { name: "services", ir } })).json();
  await page.goto(`/p/${id}`);
  const palette = page.getByRole("navigation", { name: "Palette" });
  const nodes = page.locator(".react-flow__node");
  await expect(nodes).toHaveCount(17);
  await expect(palette.getByRole("heading", { name: /^More AWS services \(\d{3}\)$/ })).toBeVisible();

  await palette.getByRole("searchbox").fill("redshift");
  await palette.locator('[data-service="amazon-redshift"]').dragTo(page.locator("main"), {
    targetPosition: { x: 200, y: 60 },
  });
  await expect(nodes).toHaveCount(18);
  const placed = nodes.filter({ hasText: "Amazon Redshift" });
  await expect(placed).toContainText("Not priced or exported yet");

  // Found by need, without knowing any product name.
  await palette.getByRole("searchbox").fill("");
  await palette.getByTitle(/^Run reports and SQL/).click();
  await expect(palette.locator('[data-service="amazon-redshift"]')).toContainText("Redshift");

  // A service one of the supported parts already deploys adds that part.
  await palette.getByRole("searchbox").fill("amazon simple storage");
  const s3 = palette.locator('[data-service="amazon-simple-storage-service"]');
  await expect(s3).toContainText("Adds Object storage, priced");
  await s3.press("Enter");
  await expect(nodes).toHaveCount(19);
  await expect(nodes.filter({ hasText: "Amazon Redshift" })).toHaveCount(1);

  // The other clouds list their own services, and the match can be changed.
  await page.getByRole("banner").getByText("Azure", { exact: true }).click();
  await expect(palette.getByRole("searchbox", { name: "Search Azure services" })).toBeVisible();
  await expect(placed).toContainText("Microsoft Fabric"); // the closest match, filled in when it was placed
  await placed.click();
  await page.getByRole("complementary", { name: "Inspector" }).getByLabel("Azure", { exact: true }).selectOption({ label: "Azure Synapse Analytics" });
  await expect(placed).toContainText("Azure Synapse Analytics");
});
