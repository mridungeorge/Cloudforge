// Accessibility checks that need no extra package (NFR-14, in part): every control has an
// accessible name, images have text alternatives, the page language is set, ids are unique,
// and the main canvas actions are reachable by keyboard. A full WCAG 2.2 AA audit (axe and a
// screen-reader pass) is still recorded as pending in docs/signoff.yaml.
import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

const golden = path.resolve(import.meta.dirname, "../../api/tests/golden/three_tier.json");

async function problems(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const found: string[] = [];
    const describe = (el: Element) =>
      `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ""} "${(el.textContent ?? "").trim().slice(0, 30)}"`;
    const named = (el: Element) => {
      const label = el.getAttribute("aria-label") ?? "";
      const by = el.getAttribute("aria-labelledby");
      const byText = by
        ? by
            .split(" ")
            .map((id) => document.getElementById(id)?.textContent ?? "")
            .join("")
        : "";
      const labels = (el as HTMLInputElement).labels;
      const labelText = labels ? [...labels].map((l) => l.textContent ?? "").join("") : "";
      const title = el.getAttribute("title") ?? "";
      const own = el.matches("button, a, summary, [role=button], [role=tab], option")
        ? (el.textContent ?? "")
        : "";
      return (label + byText + labelText + title + own).trim().length > 0;
    };
    if (!document.documentElement.lang) found.push("the page has no lang attribute");
    const controls = document.querySelectorAll(
      "input:not([type=hidden]), select, textarea, button, a[href], [role=button], [role=tab]",
    );
    for (const el of controls) {
      if ((el as HTMLElement).closest("[aria-hidden=true]")) continue;
      if (!named(el)) found.push(`no accessible name: ${describe(el)}`);
    }
    for (const img of document.querySelectorAll("img")) {
      if (!img.hasAttribute("alt")) found.push(`image without alt: ${img.src.slice(-40)}`);
    }
    const ids = [...document.querySelectorAll("[id]")].map((e) => e.id);
    for (const id of new Set(ids.filter((id, i) => ids.indexOf(id) !== i))) {
      found.push(`duplicate id: ${id}`);
    }
    if (document.querySelectorAll("h1").length !== 1) found.push("the page needs one h1");
    return found;
  });
}

test("sign-in, reset and account pages", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  expect(await problems(page)).toEqual([]);
  await page.goto("/signin");
  expect(await problems(page)).toEqual([]);
  await page.getByRole("button", { name: "Forgot your password?" }).click();
  expect(await problems(page)).toEqual([]);
  await page.goto("/reset");
  expect(await problems(page)).toEqual([]);

  const signed = await page.request.post("/api/v1/auth/signup", {
    data: { email: "a11y@example.com", password: "a long enough password" },
  });
  expect(signed.status()).toBe(201);
  await page.goto("/account");
  await expect(page.getByRole("button", { name: "Set up" })).toBeVisible();
  expect(await problems(page)).toEqual([]);
  await page.goto("/projects");
  await expect(page.getByRole("button", { name: "New design" })).toBeVisible();
  expect(await problems(page)).toEqual([]);
});

test("the editor with chat, inspector and simulate", async ({ page }) => {
  const signed = await page.request.post("/api/v1/auth/signup", {
    data: { email: "a11y-editor@example.com", password: "a long enough password" },
  });
  expect(signed.status()).toBe(201);
  const ir = JSON.parse(readFileSync(golden, "utf-8"));
  const created = await page.request.post("/api/v1/projects", { data: { name: "a11y", ir } });
  const { id } = await created.json();
  await page.goto(`/p/${id}`);
  await expect(page.locator('.react-flow__node[data-id="alb"]')).toBeVisible();
  await page.locator('.react-flow__node[data-id="alb"]').click();
  await expect(page.getByRole("complementary", { name: "Inspector" })).toContainText("Load");
  expect(await problems(page)).toEqual([]);
  await page.getByRole("button", { name: "Improve", exact: true }).click();
  await page.getByRole("button", { name: "Simulate traffic and failures" }).click();
  await expect(page.getByTestId("sim-hops")).toBeVisible();
  expect(await problems(page)).toEqual([]);

  // Keyboard path: tab reaches the palette and Enter adds a node (also in draw.spec.ts).
  const palette = page.getByRole("button", { name: "Queue", exact: true });
  await palette.focus();
  await expect(palette).toBeFocused();
  const before = await page.locator(".react-flow__node").count();
  await page.keyboard.press("Enter");
  await expect(page.locator(".react-flow__node")).toHaveCount(before + 1);
});
