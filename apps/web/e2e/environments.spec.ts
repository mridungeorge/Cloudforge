// One design is built as several environments, each with its own size and cost (Decision 246).
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

const golden = path.resolve(import.meta.dirname, "../../api/tests/golden/three_tier.json");

test("add a small dev environment, see its cost, and remove it", async ({ page }) => {
  await page.request.post("/api/v1/auth/signup", {
    data: { email: "environments@example.com", password: "a long enough password" },
  });
  const ir = JSON.parse(readFileSync(golden, "utf-8"));
  const { id } = await (await page.request.post("/api/v1/projects", { data: { name: "envs", ir } })).json();
  await page.goto(`/p/${id}`);
  await page.getByRole("button", { name: "Environments" }).click();
  const panel = page.getByRole("region", { name: "Environments" });
  await panel.getByLabel("New environment").fill("dev");
  await panel.getByRole("button", { name: "Add environment" }).click();

  const cost = async (row: string) => {
    const cell = panel.getByRole("row", { name: new RegExp(`^${row}`) }).getByRole("cell").nth(2);
    await expect(cell).toContainText("USD");
    return Number((await cell.innerText()).replace(/[^0-9.]/g, ""));
  };
  await expect(panel.getByLabel("Size of dev")).toHaveValue("small");
  const [prod, dev] = [await cost("prod"), await cost("dev")];
  expect(dev).toBeGreaterThan(0);
  expect(dev).toBeLessThan(prod);
  await expect(panel.getByTestId("environments-total")).toContainText((prod + dev).toFixed(2));

  const own = panel.getByRole("checkbox", { name: /own AWS account/ });
  await own.check();
  await expect(page.getByTestId("saving")).toHaveText("Saved");
  await page.reload();
  await page.getByRole("button", { name: "Environments" }).click();
  await expect(own).toBeChecked();

  await panel.getByLabel("Size of dev").selectOption("same");
  await expect.poll(() => cost("dev")).toBe(prod);
  await panel.getByRole("button", { name: "Remove dev" }).click();
  await expect(panel.getByLabel("Size of dev")).toHaveCount(0);
});
