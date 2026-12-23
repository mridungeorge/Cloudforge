// A new person reaches a complete first design without drawing it (Decision 245).
import { expect, test } from "@playwright/test";

async function signedIn(page: import("@playwright/test").Page, email: string) {
  const signup = await page.request.post("/api/v1/auth/signup", {
    data: { email, password: "a long enough password" },
  });
  expect(signup.status()).toBe(201);
}

test("a new design starts from a template in the chosen region and environment", async ({ page }) => {
  await signedIn(page, "template@example.com");
  await page.goto("/projects");
  await page.getByLabel("Project name").fill("orders");
  await page.getByLabel("Region").selectOption({ label: "Australia Southeast (Melbourne)" });
  await page.getByLabel("Environment").selectOption("staging");
  const choice = page.getByRole("button", { name: /^Serverless API/ });
  await choice.click();
  await expect(choice).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "New design" }).click();
  await expect(page.locator(".react-flow__node")).toHaveCount(9); // eight parts and the internet
  await expect(page.getByRole("region", { name: "Start this design" })).toHaveCount(0);
  const [summary] = await (await page.request.get("/api/v1/projects")).json();
  const { ir } = await (await page.request.get(`/api/v1/projects/${summary.id}`)).json();
  expect([ir.placement.primary_region, ir.project.environment]).toEqual(["au_southeast", "staging"]);
});

test("an empty design offers templates on the canvas, and undo takes one back", async ({ page }) => {
  await signedIn(page, "blank@example.com");
  const { id } = await (await page.request.post("/api/v1/projects", { data: { name: "blank" } })).json();
  await page.goto(`/p/${id}`);
  const start = page.getByRole("region", { name: "Start this design" });
  await start.getByRole("button", { name: /^Static site/ }).click();
  await expect(start).toHaveCount(0);
  await expect(page.locator(".react-flow__node").nth(2)).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(start).toBeVisible();
});

test("a template stays tidy when parts are added, undone and reopened", async ({ page }) => {
  await signedIn(page, "tidy@example.com");
  const { id } = await (
    await page.request.post("/api/v1/projects", { data: { name: "tidy", template: "three_tier_web" } })
  ).json();
  await page.goto(`/p/${id}`);
  const nodes = page.locator(".react-flow__node");
  await expect(nodes.nth(5)).toBeVisible();
  const before = await nodes.count();
  // Parts whose boxes touch, leaving out the containers that hold them.
  const overlaps = () =>
    page.evaluate(() => {
      const all = [...document.querySelectorAll<HTMLElement>(".react-flow__node-resource, .react-flow__node-internet")].map(
        (n) => ({ id: n.dataset.id, r: n.getBoundingClientRect() }),
      );
      return all.flatMap((a, i) =>
        all
          .slice(i + 1)
          .filter(
            (b) =>
              a.r.left < b.r.right - 1 && b.r.left < a.r.right - 1 && a.r.top < b.r.bottom - 1 && b.r.top < a.r.bottom - 1,
          )
          .map((b) => `${a.id} on ${b.id}`),
      );
    });
  expect(await overlaps()).toEqual([]);

  const palette = page.getByRole("navigation", { name: "Palette" });
  for (const kind of ["queue", "object_storage", "cache", "vm_single"]) {
    await palette.locator(`[data-kind="${kind}"]`).press("Enter");
  }
  await expect(nodes).toHaveCount(before + 4);
  await expect(page.getByTestId("saving")).toHaveText("Saved");
  expect(await overlaps()).toEqual([]);

  await page.getByRole("button", { name: "Undo" }).click();
  await expect(nodes).toHaveCount(before + 3);
  expect(await overlaps()).toEqual([]);

  await page.reload();
  await expect(nodes).toHaveCount(before + 3);
  expect(await overlaps()).toEqual([]);
});
