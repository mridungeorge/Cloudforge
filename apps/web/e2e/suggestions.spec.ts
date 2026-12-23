// The app suggests measured changes and other services, and applying one can be undone (Decision 249).
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

const golden = path.resolve(import.meta.dirname, "../../api/tests/golden/container_platform.json");

test("see what a change gains and costs, apply it, and undo it", async ({ page }) => {
  await page.request.post("/api/v1/auth/signup", {
    data: { email: "suggestions@example.com", password: "a long enough password" },
  });
  const ir = JSON.parse(readFileSync(golden, "utf-8"));
  const { id } = await (await page.request.post("/api/v1/projects", { data: { name: "advice", ir } })).json();
  await page.goto(`/p/${id}`);
  const nodes = page.locator(".react-flow__node");
  await expect(nodes.nth(5)).toBeVisible();
  const before = await nodes.count();

  await page.getByRole("button", { name: "Suggestions" }).click();
  const panel = page.getByRole("region", { name: "Suggestions" });
  const cache = panel.getByRole("listitem").filter({ has: page.getByRole("heading", { name: /^Put a cache in front of/ }) });
  await expect(cache).toContainText(/USD \d+\.\d\d a month more/);
  await expect(cache).toContainText("What to weigh up");
  await cache.getByRole("button", { name: /^Apply/ }).click();
  await expect(nodes).toHaveCount(before + 1);
  await expect(cache).toHaveCount(0); // it is there now, so it is no longer suggested

  const signIn = panel.getByRole("listitem").filter({ has: page.getByRole("heading", { name: "User sign-in" }) });
  await expect(signIn.getByRole("link", { name: "Amazon Cognito" })).toBeVisible();
  await signIn.getByRole("button", { name: "Add Amazon Cognito" }).click();
  await expect(nodes.filter({ hasText: "User sign-in" })).toBeVisible();

  await page.getByRole("button", { name: "Undo" }).click();
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(nodes).toHaveCount(before);
});
