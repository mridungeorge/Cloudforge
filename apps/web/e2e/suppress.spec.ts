// A security check is suppressed with a written reason, then restored (section 12).
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

const golden = path.resolve(import.meta.dirname, "../../api/tests/golden/serverless_api.json");

test("a suppression is saved in the design with its reason", async ({ page }) => {
  const signed = await page.request.post("/api/v1/auth/signup", {
    data: { email: "suppress-check@example.com", password: "a long enough password" },
  });
  expect(signed.status()).toBe(201);
  const ir = JSON.parse(readFileSync(golden, "utf-8"));
  const created = await page.request.post("/api/v1/projects", { data: { name: "skips", ir } });
  const { id } = await created.json();
  await page.goto(`/p/${id}`);
  await page.getByRole("button", { name: "Improve", exact: true }).click();
  await page.getByRole("button", { name: "Accepted risks" }).click();
  const panel = page.getByRole("region", { name: "Accepted risks" });
  await panel.getByLabel("Check id").fill("CKV_AWS_18");
  await panel.getByLabel(/Reason/).fill("Access logs are collected at the CDN instead.");
  await panel.getByRole("button", { name: "Accept this risk" }).click();
  await expect(panel).toContainText("Access logs are collected at the CDN instead.");

  await page.reload();
  await page.getByRole("button", { name: "Improve", exact: true }).click();
  await page.getByRole("button", { name: "Accepted risks" }).click();
  await panel.getByRole("button", { name: "Remove CKV_AWS_18" }).click();
  await expect(panel).toContainText("None.");
});
