// Phase 1 done-when: a three-tier design is drawn by hand and reloads identically (FR-05, FR-06).
import { expect, test, type Page } from "@playwright/test";

const saved = (page: Page) => expect(page.getByTestId("saving")).toHaveText("Saved");
const node = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`);

async function drop(page: Page, kind: string, id: string, onto: string | null, x: number, y: number) {
  const target = onto ? node(page, onto) : page.locator(".react-flow__pane");
  await page
    .locator(`[data-kind="${kind}"]`)
    .dragTo(target, { targetPosition: { x, y }, force: true });
  await expect(node(page, id)).toBeVisible();
  await saved(page);
}

async function connect(page: Page, from: string, to: string) {
  const start = node(page, from).locator(".react-flow__handle.source");
  await start.dragTo(node(page, to).locator(".react-flow__handle.target"), { force: true });
  await expect(page.locator(`.react-flow__edge[data-id="${from}->${to}"]`)).toBeAttached();
  await saved(page);
}

const snapshot = (page: Page) =>
  page.evaluate(() => ({
    nodes: [...document.querySelectorAll<HTMLElement>(".react-flow__node")]
      .map((n) => [n.dataset.id, n.style.transform, n.style.width, n.style.height, n.innerText])
      .sort(),
    edges: [...document.querySelectorAll<HTMLElement>(".react-flow__edge")]
      .map((e) => e.dataset.id)
      .sort(),
  }));

async function signUp(page: import("@playwright/test").Page, email: string) {
  const response = await page.request.post("/api/v1/auth/signup", {
    data: { email, password: "a long enough password" },
  });
  expect(response.status()).toBe(201);
}

test("draw a three-tier design by hand and reload it identically", async ({ page }) => {
  await signUp(page, "draw@example.com");
  await page.goto("/projects");
  await page.getByLabel("Project name").fill("three tier");
  await page.getByRole("button", { name: "New design" }).click();
  await expect(page.getByTestId("version")).toHaveText("v1");

  // Positions are offsets within the drop target at the initial zoom of 1.
  await drop(page, "network", "network_1", null, 260, 60);
  await drop(page, "subnet_tier", "subnet_tier_1", "network_1", 30, 60);
  await drop(page, "subnet_tier", "subnet_tier_2", "network_1", 310, 60);
  await drop(page, "subnet_tier", "subnet_tier_3", "network_1", 600, 60);
  await drop(page, "load_balancer_http", "load_balancer_http_1", "subnet_tier_1", 30, 80);
  await drop(page, "vm_group", "vm_group_1", "subnet_tier_2", 30, 80);
  await drop(page, "sql_database", "sql_database_1", "subnet_tier_3", 30, 80);

  await connect(page, "internet", "load_balancer_http_1");
  await connect(page, "load_balancer_http_1", "vm_group_1");
  await connect(page, "vm_group_1", "sql_database_1");

  // Move a node by hand so a user-chosen position has to survive.
  const box = (await node(page, "vm_group_1").boundingBox())!;
  await page.mouse.move(box.x + 60, box.y + 20);
  await page.mouse.down();
  await page.mouse.move(box.x + 60, box.y + 120, { steps: 8 });
  await page.mouse.up();
  await saved(page);

  const id = page.url().split("/p/")[1];
  const before = await (await page.request.get(`/api/v1/projects/${id}`)).json();
  expect(
    before.ir.nodes.map((n: { id: string; parent: string | null }) => [n.id, n.parent]),
  ).toEqual([
    ["network_1", null],
    ["subnet_tier_1", "network_1"],
    ["subnet_tier_2", "network_1"],
    ["subnet_tier_3", "network_1"],
    ["load_balancer_http_1", "subnet_tier_1"],
    ["vm_group_1", "subnet_tier_2"],
    ["sql_database_1", "subnet_tier_3"],
  ]);
  const check = await page.request.post("/api/v1/ir/validate", { data: before.ir });
  expect(await check.json()).toEqual({ valid: true, issues: [] });
  const drawn = await snapshot(page);

  await page.reload();
  await expect(node(page, "sql_database_1")).toBeVisible();
  await expect(page.locator(".react-flow__edge")).toHaveCount(3);
  await expect.poll(() => snapshot(page)).toEqual(drawn);
  expect(await (await page.request.get(`/api/v1/projects/${id}`)).json()).toEqual(before);

  // A refused connection explains why and changes nothing.
  const start = node(page, "sql_database_1").locator(".react-flow__handle.source");
  await start.dragTo(node(page, "vm_group_1").locator(".react-flow__handle.target"), {
    force: true,
  });
  await expect(page.getByRole("alert").filter({ hasText: "Not applied" })).toContainText("sql_database cannot call vm_group");
  await expect(page.locator(".react-flow__edge")).toHaveCount(3);

  // Undo and redo walk the history.
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.locator(".react-flow__edge")).toHaveCount(2);
  await page.getByRole("button", { name: "Redo" }).click();
  await expect(page.locator(".react-flow__edge")).toHaveCount(3);
});
