// A Terraform plan is shown on the design, in the browser only (Decision 251).
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

const golden = path.resolve(import.meta.dirname, "../../api/tests/golden/three_tier.json");

test("open a plan, see what it would do to each part, and what is at risk", async ({ page }) => {
  await page.request.post("/api/v1/auth/signup", {
    data: { email: "plan@example.com", password: "a long enough password" },
  });
  const ir = JSON.parse(readFileSync(golden, "utf-8"));
  const { id } = await (await page.request.post("/api/v1/projects", { data: { name: "plan", ir } })).json();
  await page.goto(`/p/${id}`);
  await page.getByRole("button", { name: "Export", exact: true }).click();
  await page.getByRole("button", { name: "Check a Terraform plan" }).click();
  const panel = page.getByRole("region", { name: "Terraform plan" });

  const secret = "hunter2-stays-here";
  const sent: string[] = [];
  page.on("request", (r) => sent.push(r.postData() ?? ""));
  const change = (type: string, index: string, actions: string[]) => ({
    address: `module.data.${type}.this["${index}"]`, mode: "managed", type, index, change: { actions, after: { password: secret } },
  });
  const plan = {
    resource_changes: [change("aws_db_instance", "db", ["delete", "create"]), change("aws_launch_template", "web", ["update"])],
    resource_drift: [change("aws_security_group", "web", ["update"])],
  };
  const file = { name: "plan.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(plan)) };
  await panel.getByLabel("Terraform plan file").setInputFiles(file);
  await expect(panel).toContainText("Data at risk: Orders");
  await expect(panel).toContainText("Changed outside Terraform");
  await expect(page.locator('.react-flow__node[data-id="db"]').getByTestId("plan-tag")).toHaveText("will be replaced");
  await expect(page.locator('.react-flow__node[data-id="web"]').getByTestId("plan-tag")).toHaveText("will change, changed by hand");
  await page.waitForTimeout(500);
  expect(sent.join("")).not.toContain(secret);

  await panel.getByLabel("Terraform plan file").setInputFiles({ ...file, buffer: Buffer.from("not json") });
  await expect(panel.getByRole("alert")).toContainText("terraform show -json");
  await expect(page.getByTestId("plan-tag")).toHaveCount(0);
});
