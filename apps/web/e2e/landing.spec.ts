// The public landing page: engine figures, the scroll story, reduced motion and small screens.
import { expect, test } from "@playwright/test";
import figures from "../lib/landing-figures.json" with { type: "json" };
import { money } from "../lib/landing";

test("the story plays through to the export and the call to action signs you in", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator(".lp.anim")).toHaveCount(1);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByTestId("source")).toContainText(figures.catalog_version);

  // Scroll to the end of the pinned story: the export card and its checkers are showing.
  await page.evaluate(() => {
    const story = document.querySelector<HTMLElement>(".story")!;
    window.scrollTo(0, story.offsetTop + story.offsetHeight - window.innerHeight - 2);
  });
  await expect(page.locator(".files")).toBeVisible();
  await expect(page.locator(".checks li").last()).toHaveCSS("opacity", "1", { timeout: 10_000 });
  await expect(page.getByTestId("cost-aws").locator(".v")).toHaveText(
    money(figures.clouds.aws.on_demand),
  );

  // The AI section sits after the story and is visible even while the story is animated.
  await page.getByRole("heading", { name: "AI systems, designed the same way." }).scrollIntoViewIfNeeded();
  await expect(page.getByTestId("ai-sample")).toBeVisible();

  await page.getByRole("link", { name: "Start a design" }).last().click();
  await expect(page).toHaveURL(/\/signin$/);
});

test.describe("reduced motion on a phone", () => {
  test.use({ reducedMotion: "reduce", viewport: { width: 390, height: 844 } });

  test("every step and figure reads top to bottom, with no sideways scroll", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator(".lp")).toBeVisible();
    await expect(page.locator(".lp.anim")).toHaveCount(0);
    for (const heading of ["Say what you need, or draw it.", "It tells you when the design falls short."]) {
      await expect(page.getByRole("heading", { name: heading })).toBeVisible();
    }
    await expect(page.getByTestId("availability")).toHaveText(
      `${Number(figures.clouds.aws.availability_pct).toFixed(2)}%`,
    );
    await expect(page.getByTestId("cost-gcp")).toContainText(
      "gcp" in figures.clouds ? "$" : "Price data pending",
    );
    // The AI section reads the same engine figures (AFR-05): unpriced parts are counted, not hidden.
    await expect(page.getByRole("heading", { name: "AI systems, designed the same way." })).toBeVisible();
    const sample = page.getByTestId("ai-sample");
    await expect(sample).toContainText(money(figures.ai.sample.priced_monthly_usd));
    await expect(sample).toContainText(`${figures.ai.sample.unpriced} of ${figures.ai.sample.parts} parts`);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    expect(wide).toBe(false);
  });
});
