// An AI design gets the same help as a cloud design: a pattern to start from, measured suggestions,
// options side by side, team review, and a phone layout (Decision 259).
import { expect, test, type Page } from "@playwright/test";

async function newDesign(page: Page, email: string) {
  await page.request.post("/api/v1/auth/signup", { data: { email, password: "a long enough password" } });
  await page.goto("/projects");
  await page.getByLabel("Project name").fill("Help desk");
  await page.getByLabel("What to design").selectOption("ai");
}

test("start from a pattern, apply a suggestion, undo it, and use an option", async ({ page }) => {
  await newDesign(page, "ai-advice@example.com");
  await page.getByRole("group", { name: "Start from" }).getByRole("button", { name: /documents/i }).first().click();
  await page.getByRole("button", { name: "New design" }).click();
  await page.waitForURL(/\/ai\//);
  const nodes = page.locator(".react-flow__node");
  await expect(nodes.nth(5)).toBeVisible();
  const before = await nodes.count();

  await page.getByRole("button", { name: "Suggestions" }).click();
  const panel = page.getByRole("region", { name: "Suggestions" });
  await expect(panel).toContainText("only your evals can show it");
  await expect(panel).toContainText("Set the requests per day");
  const backup = panel.getByRole("listitem").filter({ has: page.getByRole("heading", { name: /a fallback model$/ }) });
  await expect(backup.first()).toContainText("What to weigh up");
  await backup.first().getByRole("button", { name: /^Apply/ }).click();
  await expect(nodes).toHaveCount(before + 1);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(nodes).toHaveCount(before);
  await expect(panel.getByRole("heading", { name: "Practices worth a look" })).toBeVisible();
  await panel.getByRole("button", { name: "Close" }).click();

  await page.getByRole("button", { name: "Options" }).click();
  const options = page.getByRole("region", { name: "Design options" });
  await expect(options.getByRole("columnheader", { name: /Lowest cost/ })).toBeVisible();
  await expect(options).toContainText("Run your evals on both");
  await options.getByRole("button", { name: "Use: Stays up through failures" }).click();
  await expect(nodes).not.toHaveCount(before);
});

test("an AI export waits for another person's approval", async ({ page }) => {
  await newDesign(page, "ai-maker@example.com");
  await page.getByRole("button", { name: "New design" }).click();
  await page.waitForURL(/\/ai\//);
  const start = page.getByRole("region", { name: "Start this design" });
  await start.getByRole("button").first().click();
  await expect(page.locator(".react-flow__node").first()).toBeVisible();
  await expect(start).toHaveCount(0);
  const id = page.url().split("/").pop();
  await page.request.post("/api/v1/auth/signup", {
    data: { email: "ai-checker@example.com", password: "a long enough password" },
    headers: { cookie: "" },
  }); // the second person; the first signs in again below
  await page.request.post("/api/v1/auth/login", {
    data: { email: "ai-maker@example.com", password: "a long enough password" },
  });
  await page.request.put(`/api/v1/projects/${id}/members`, { data: { email: "ai-checker@example.com", role: "editor" } });
  await page.reload();
  await page.getByRole("button", { name: "Review", exact: true }).click();
  const review = page.getByRole("region", { name: "Review" });
  await review.getByLabel(/Require an approval/).check();
  await expect(review.getByRole("status")).toContainText("cannot be exported");
  await page.getByRole("tab", { name: "Export" }).click();
  await page.getByRole("button", { name: "Generate and check" }).click();
  await expect(page.getByRole("tabpanel").getByRole("alert")).toContainText("needs an approval");
});

test("on a phone one pane shows at a time and nothing is wider than the screen", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await newDesign(page, "ai-phone@example.com");
  await page.getByRole("button", { name: "New design" }).click();
  await page.waitForURL(/\/ai\//);
  await page.getByRole("region", { name: "Start this design" }).getByRole("button").first().click();
  await expect(page.locator(".react-flow__node").first()).toBeVisible();
  const show = page.getByRole("group", { name: "Show" });
  for (const [pane, seen] of [
    ["Parts", page.getByRole("navigation", { name: "Components" })],
    ["Details", page.getByRole("complementary", { name: "Design details" })],
    ["Chat", page.getByRole("region", { name: "Architect chat" })],
    ["Diagram", page.getByRole("main", { name: "Design canvas" })],
  ] as const) {
    await show.getByRole("button", { name: pane }).click();
    await expect(seen).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  }
  await page.getByRole("button", { name: "Tools" }).click();
  await page.getByRole("button", { name: "Options" }).click();
  await expect(page.getByRole("region", { name: "Options table" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});
