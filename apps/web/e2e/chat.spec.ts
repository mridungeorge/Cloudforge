// Chat edits the design shown on the canvas, and the change can be rejected (FR-02, FR-06).
// The model is scripted (e2e/api_server.py); this tests the wiring, not the model.
import { expect, test } from "@playwright/test";

async function signUp(page: import("@playwright/test").Page, email: string) {
  const response = await page.request.post("/api/v1/auth/signup", {
    data: { email, password: "a long enough password" },
  });
  expect(response.status()).toBe(201);
}

test("a chat turn changes the canvas and can be rejected", async ({ page }) => {
  await signUp(page, "chat@example.com");
  await page.goto("/projects");
  await page.getByLabel("Project name").fill("chat");
  await page.getByRole("button", { name: "New design" }).click();
  await expect(page.getByTestId("version")).toHaveText("v1");

  // People are told who receives their text before they send any.
  await expect(page.getByLabel("Message the architect")).toHaveAccessibleDescription(
    /sent to .* AI service.*Do not enter personal or confidential information/,
  );
  await page.getByLabel("Message the architect").fill("a docs site");
  await page.getByRole("button", { name: "Send", exact: true }).click();

  await expect(page.getByText("I added a static site behind a CDN.")).toBeVisible();
  await expect(page.getByTestId("version")).toHaveText("v2");
  await expect(page.locator('.react-flow__node[data-id="site"]')).toBeVisible();
  await expect(page.getByTestId("turn-changes")).toContainText("added site (static_site)");
  await expect(page.getByTestId("summary")).toContainText("a month");
  await page.screenshot({ path: "test-results/chat.png" });

  await page.getByRole("button", { name: "Reject these changes" }).click();
  await expect(page.getByTestId("version")).toHaveText("v1");
  await expect(page.locator('.react-flow__node[data-id="site"]')).toHaveCount(0);
});
