// The canvas stays smooth at 200 nodes: at least 30 frames a second while panning (NFR-06).
// Measured in the test browser on the machine running it, so it is a floor, not a benchmark.
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

const golden = path.resolve(import.meta.dirname, "../../api/tests/golden/three_tier.json");

test("panning a 200-node design holds 30 frames a second", async ({ page }) => {
  const signed = await page.request.post("/api/v1/auth/signup", {
    data: { email: "scale@example.com", password: "a long enough password" },
  });
  expect(signed.status()).toBe(201);
  const ir = JSON.parse(readFileSync(golden, "utf-8"));
  for (let i = 0; ir.nodes.length < 200; i++) {
    ir.nodes.push({ id: `queue_${i}`, kind: "queue", name: `Queue ${i}` });
  }
  const created = await page.request.post("/api/v1/projects", { data: { name: "scale", ir } });
  expect(created.status()).toBe(201);
  const { id } = await created.json();
  await page.goto(`/p/${id}`);
  await expect(page.locator(".react-flow__node")).toHaveCount(201); // plus the internet node

  const pane = (await page.locator(".react-flow__pane").boundingBox())!;
  const x = pane.x + pane.width / 2;
  const y = pane.y + pane.height / 2;
  await page.evaluate(() => {
    const w = window as unknown as { frames_: number; counting: boolean };
    w.frames_ = 0;
    w.counting = true;
    const tick = () => {
      w.frames_++;
      if (w.counting) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });
  const started = Date.now();
  await page.mouse.move(x, y);
  await page.mouse.down();
  for (let step = 0; step < 120; step++) {
    await page.mouse.move(x + Math.sin(step / 10) * 300, y + Math.cos(step / 10) * 200);
  }
  await page.mouse.up();
  const seconds = (Date.now() - started) / 1000;
  const frames = await page.evaluate(() => {
    const w = window as unknown as { frames_: number; counting: boolean };
    w.counting = false;
    return w.frames_;
  });
  const fps = frames / seconds;
  console.log(`canvas: ${fps.toFixed(1)} frames a second over ${seconds.toFixed(1)} s`);
  expect(fps).toBeGreaterThanOrEqual(30);
});
