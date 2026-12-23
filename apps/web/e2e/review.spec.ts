// Two people review a design: a comment on a part, and approval by someone who did not make it (Decision 254).
import { expect, test, type Page } from "@playwright/test";

const password = "a long enough password";

async function open(page: Page, id: string) {
  await page.goto(`/p/${id}`);
  await page.getByRole("button", { name: "Review", exact: true }).click();
  return page.getByRole("region", { name: "Review" });
}

test("comment on a part, require an approval, and have the other person approve", async ({ page, browser, baseURL }) => {
  await page.request.post("/api/v1/auth/signup", { data: { email: "maker@example.com", password } });
  const other = await (await browser.newContext({ baseURL })).newPage();
  await other.request.post("/api/v1/auth/signup", { data: { email: "checker@example.com", password } });
  const { id } = await (
    await page.request.post("/api/v1/projects", { data: { name: "reviewed", template: "serverless_api" } })
  ).json();
  await page.request.put(`/api/v1/projects/${id}/members`, { data: { email: "checker@example.com", role: "editor" } });

  const mine = await open(page, id);
  await mine.getByLabel(/Require an approval/).check();
  await expect(mine.getByRole("status")).toContainText("cannot be exported");
  await mine.getByRole("button", { name: "Approve version 1" }).click();
  await expect(mine.getByRole("alert")).toContainText("someone else has to approve it");

  const theirs = await open(other, id);
  await theirs.getByLabel("Comment").fill("Should <b>Table</b> have backups?");
  await theirs.getByLabel("About").selectOption({ label: "Table" });
  await theirs.getByRole("button", { name: "Add comment" }).click();
  await expect(theirs.getByRole("listitem")).toContainText("Should <b>Table</b> have backups?");
  await theirs.getByRole("button", { name: "Approve version 1" }).click();
  await expect(theirs.getByRole("status")).toContainText("Approved by checker@example.com");

  await page.reload();
  await page.getByRole("button", { name: "Review", exact: true }).click();
  await expect(mine.getByRole("status")).toContainText("Approved by checker@example.com");
  await mine.getByRole("button", { name: "Resolve" }).click();
  await expect(mine).toContainText("No open comments.");
});
