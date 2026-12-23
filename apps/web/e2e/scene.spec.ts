// The 3D view draws the design and shares the Inspector with the 2D canvas (FR-05).
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

const golden = path.resolve(import.meta.dirname, "../../api/tests/golden/three_tier.json");

test.use({ launchOptions: { args: ["--enable-unsafe-swiftshader"] } });

test("the 3D view shows the design and opens the inspector", async ({ page }, info) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const signed = await page.request.post("/api/v1/auth/signup", {
    data: { email: "scene-view@example.com", password: "a long enough password" },
  });
  expect(signed.status()).toBe(201);
  const ir = JSON.parse(readFileSync(golden, "utf-8"));
  const created = await page.request.post("/api/v1/projects", { data: { name: "spatial", ir } });
  const { id } = await created.json();
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto(`/p/${id}`);
  await expect(page.getByTestId("summary")).toContainText("a month");

  await page.getByRole("button", { name: "View", exact: true }).click();
  await page.getByRole("button", { name: "3D view" }).click();
  const view = page.getByRole("region", { name: "3D view" });
  await expect(view.locator("canvas")).toBeVisible();
  await page.getByRole("button", { name: "View", exact: true }).click();
  await expect(page.getByRole("button", { name: "Save diagram as SVG" })).toBeDisabled();
  await page.keyboard.press("Escape");

  const list = view.getByRole("list", { name: "Components in the 3D view" });
  await list.getByRole("button", { name: /^Orders/ }).click();
  const inspector = page.getByRole("complementary", { name: "Inspector" });
  await expect(inspector.getByRole("tabpanel").getByLabel("Name")).toHaveValue("Orders");
  await page.waitForTimeout(1500);
  await page.screenshot({ path: process.env.SCENE_SHOT ?? info.outputPath("scene.png") });

  await page.getByRole("button", { name: "View", exact: true }).click();
  await page.getByRole("button", { name: "3D view" }).click();
  await expect(page.locator('.react-flow__node[data-id="db"]')).toBeVisible();
  expect(errors).toEqual([]);
});
