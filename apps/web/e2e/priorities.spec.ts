// Re-ranking priorities shows its effect before anything is saved (FR-01, phase 8).
import { expect, test } from "@playwright/test";

test("preview a ranking, then accept it", async ({ page }) => {
  const signup = await page.request.post("/api/v1/auth/signup", {
    data: { email: "rank@example.com", password: "a long enough password" },
  });
  expect(signup.status()).toBe(201);
  await page.goto("/projects");
  await page.getByLabel("Project name").fill("ranked");
  await page.getByRole("button", { name: "New design" }).click();
  await expect(page.getByTestId("version")).toHaveText("v1");

  await page.getByRole("button", { name: "Improve", exact: true }).click();
  await page.getByRole("button", { name: "Priorities" }).click();
  await page.getByLabel("Priority 1").selectOption("availability_first");
  await page.getByRole("button", { name: "Preview" }).click();
  await expect(page.getByTestId("preview")).toContainText("Placement: zones");
  await expect(page.getByTestId("preview")).toContainText("Not done by this change");
  await expect(page.getByTestId("version")).toHaveText("v1");

  await page.getByRole("button", { name: "Accept" }).click();
  await expect(page.getByTestId("version")).toHaveText("v2");
});
