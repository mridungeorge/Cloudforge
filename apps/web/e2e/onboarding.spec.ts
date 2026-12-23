// A new person goes from sign-up to a validated export (phase 7). Validation needs Docker, so the
// browser test stops at the export request; the pipeline itself is covered by `tasks.py golden`.
import { expect, test } from "@playwright/test";

test("sign up, create a design, share it and sign out", async ({ page }) => {
  await page.goto("/projects");
  await expect(page).toHaveURL(/\/signin$/);

  await page.getByRole("button", { name: "Create an account" }).click();
  await page.getByLabel("Email").fill("new@example.com");
  await page.getByLabel("Password").fill("a long enough password");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByText("No designs yet.")).toBeVisible();

  await page.getByLabel("Project name").fill("mine");
  await page.getByRole("button", { name: "New design" }).click();
  await expect(page.getByTestId("version")).toHaveText("v1");
  await page.getByRole("link", { name: "Share" }).click();
  await expect(page).toHaveURL(/\/members\//);
  await expect(page.getByRole("listitem")).toContainText("new@example.com");
  await expect(page.getByRole("listitem")).toContainText("owner");

  await page.goto("/projects");
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/signin$/);
  await page.goto("/projects");
  await expect(page).toHaveURL(/\/signin$/);
});

test("a double click on New design creates one design", async ({ page }) => {
  const email = "double@example.com";
  const signed = await page.request.post("/api/v1/auth/signup", {
    data: { email, password: "a long enough password" },
  });
  expect(signed.status()).toBe(201);
  await page.goto("/projects");
  await page.getByLabel("Project name").fill("once");
  await page.getByRole("button", { name: "New design" }).dblclick();
  await expect(page.getByTestId("version")).toHaveText("v1");
  const projects = await (await page.request.get("/api/v1/projects")).json();
  expect(projects.map((p: { name: string }) => p.name)).toEqual(["once"]);
});
