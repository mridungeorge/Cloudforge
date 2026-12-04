// Two-step sign-in and the forgot-password form, as a person uses them (brief section 12).
import { expect, test, type Page } from "@playwright/test";
import { createHmac } from "node:crypto";

function base32(text: string): Buffer {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const c of text.replace(/=+$/, "")) bits += alphabet.indexOf(c).toString(2).padStart(5, "0");
  const bytes = [];
  for (let i = 0; i + 8 <= bits.length; i += 8) bytes.push(parseInt(bits.slice(i, i + 8), 2));
  return Buffer.from(bytes);
}

// RFC 6238 with SHA-1 and six digits; `ahead` steps into the future, which the server allows
// once, so a second code does not have to wait for the next 30 seconds.
function code(secret: string, ahead = 0): string {
  const step = Math.floor(Date.now() / 30000) + ahead;
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const digest = createHmac("sha1", base32(secret)).update(counter).digest();
  const offset = digest[digest.length - 1] & 0x0f;
  return String((digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

async function signIn(page: Page, email: string, password: string) {
  await page.goto("/signin");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("turning on two-step sign-in asks for a code at the next sign-in", async ({ page }) => {
  const email = "twostep@example.com";
  const password = "a long enough password";
  const signed = await page.request.post("/api/v1/auth/signup", { data: { email, password } });
  expect(signed.status()).toBe(201);

  await page.goto("/account");
  await page.getByRole("button", { name: "Set up" }).click();
  const secret = (await page.getByTestId("mfa-secret").innerText()).trim();
  await page.getByLabel("Six-digit code from the app").fill(code(secret));
  await page.getByRole("button", { name: "Turn on" }).click();
  await expect(page.getByRole("status")).toContainText("Two-step sign-in is on");

  await page.request.post("/api/v1/auth/logout");
  await signIn(page, email, password);
  await expect(page.getByLabel("Authentication code")).toBeVisible();
  await page.getByLabel("Authentication code").fill(code(secret, 1));
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL(/\/projects$/);
  await expect(page.getByRole("heading", { name: "CloudForge" })).toBeVisible();
});

test("forgot password answers the same for any address", async ({ page }) => {
  await page.goto("/signin");
  await page.getByRole("button", { name: "Forgot your password?" }).click();
  await page.getByLabel("Email").fill("nobody-here@example.com");
  await page.getByRole("button", { name: "Send link" }).click();
  await expect(page.getByText("a reset link is on its way")).toBeVisible();
});
