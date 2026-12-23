// Lab results pasted back as blueprint evidence (brief section 15).
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

const golden = path.resolve(import.meta.dirname, "../../api/tests/golden/three_tier.json");

test("lab results are pasted back and listed", async ({ page }) => {
  const signed = await page.request.post("/api/v1/auth/signup", {
    data: { email: "lab-evidence@example.com", password: "a long enough password" },
  });
  expect(signed.status()).toBe(201);
  const ir = JSON.parse(readFileSync(golden, "utf-8"));
  const created = await page.request.post("/api/v1/projects", { data: { name: "lab", ir } });
  const { id } = await created.json();
  await page.goto(`/p/${id}`);

  await page.getByRole("button", { name: "Improve", exact: true }).click();
  await page.getByRole("button", { name: "Lab test results" }).click();
  const panel = page.getByRole("region", { name: "Lab test results" });
  await expect(panel).toContainText("No lab results yet.");
  await panel.getByLabel("Lab results").fill(
    [
      "$ ./lab.sh results",
      "cloudforge-lab 1 2026-12-04T03:00:00Z drill=kill-instance target=web result=PASSED outage_s=4 limit_s=300",
    ].join("\n"),
  );
  await panel.getByRole("button", { name: "Add results" }).click();
  await expect(panel.getByRole("status")).toHaveText("Added 1 result; 1 other line was ignored.");
  await expect(panel).toContainText("request path down 4 s (limit 300 s)");

  await panel.getByLabel("Lab results").fill("not a result");
  await panel.getByRole("button", { name: "Add results" }).click();
  await expect(panel.getByRole("alert")).toContainText("No lab results found");

  await panel.getByRole("button", { name: "Remove all" }).click();
  await expect(panel).toContainText("No lab results yet.");
});
