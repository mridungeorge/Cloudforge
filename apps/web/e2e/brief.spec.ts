// A brief can be pasted or uploaded as a text file (FR-03).
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

const golden = path.resolve(import.meta.dirname, "../../api/tests/golden/serverless_api.json");

test("a text file fills the brief box", async ({ page }) => {
  const signed = await page.request.post("/api/v1/auth/signup", {
    data: { email: "brief-upload@example.com", password: "a long enough password" },
  });
  expect(signed.status()).toBe(201);
  const created = await page.request.post("/api/v1/projects", {
    data: { name: "brief", ir: JSON.parse(readFileSync(golden, "utf-8")) },
  });
  const { id } = await created.json();
  await page.goto(`/p/${id}`);
  await page.getByRole("button", { name: "Improve", exact: true }).click();
  await page.getByRole("button", { name: "AI review and briefs" }).click();
  const tools = page.getByRole("region", { name: "Assistant tools" });
  await tools.getByLabel(/upload a text file/).setInputFiles({
    name: "brief.md",
    mimeType: "text/markdown",
    buffer: Buffer.from("# Orders API\nServe 200 requests a second in Sydney."),
  });
  await expect(tools.getByLabel("Paste a brief, RFP or notes")).toHaveValue(
    "# Orders API\nServe 200 requests a second in Sydney.",
  );
});
