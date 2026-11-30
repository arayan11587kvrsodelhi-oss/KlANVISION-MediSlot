export default async function run(page) {
  const out = {};
  const stamp = Date.now();

  // ---- Patient registration against the API ----
  await page.goto("http://localhost:5173/#/register", { waitUntil: "load" });
  await page.waitForSelector("form");
  await page.getByLabel("Full name").fill("Asha Verma");
  await page.getByLabel("Email address").fill(`asha${stamp}@example.com`);
  await page.getByLabel("Phone number").fill("+1 555 010 0100");
  await page.locator('input[type="date"]').fill("1990-05-15");
  await page.getByLabel("Gender").selectOption("Female");
  await page.getByLabel("Password").fill("StrongPass123");
  await page.waitForTimeout(300);
  out.ageBeforeSubmit = await page.locator("p", { hasText: "Age on record" }).first().innerText();

  await Promise.all([
    page.waitForResponse((r) => r.url().includes("/api/v1/auth/register/patient"), { timeout: 10000 }),
    page.getByRole("button", { name: "Create patient account" }).click(),
  ]);
  await page.waitForURL("**/#/patient", { timeout: 10000 }).catch(() => { });
  out.afterRegisterUrl = page.url();
  out.registerRedirectedToPatient = page.url().includes("#/patient");

  // ---- Login with wrong password shows backend error ----
  await page.goto("http://localhost:5173/#/login", { waitUntil: "load" });
  await page.waitForSelector("form");
  await page.getByLabel("Email address").fill("nobody@example.com");
  await page.getByLabel("Password").fill("wrongpass1");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForTimeout(1200);
  out.loginErrorShown = await page.locator('[role="alert"]').first().innerText().catch(() => "(none)");
  out.loginStayedOnLogin = page.url().includes("#/login");

  // ---- Forgot password success state ----
  await page.goto("http://localhost:5173/#/forgot-password", { waitUntil: "load" });
  await page.waitForSelector("form");
  await page.getByLabel("Email address").fill("nobody@example.com");
  await page.getByRole("button", { name: "Send reset link" }).click();
  await page.waitForTimeout(1200);
  out.forgotSuccess = await page.locator('[role="status"]').first().innerText().catch(() => "(none)");

  // ---- Server-side log of what the frontend actually called ----
  out.calls = await page.evaluate(async () => (await fetch("http://localhost:8000/__log")).json());
  return out;
}
