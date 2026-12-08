import { expect, test } from "@playwright/test";

// Phase 1: register, personal workspace, team workspace + switcher, log out, guest mode.
// Creates a throwaway account (e2e+<timestamp>@example.com) and deletes it at the end.

const API_BASE_URL = (
  process.env.E2E_API_BASE_URL ??
  process.env.NEXT_PUBLIC_API_BASE_URL ??
  "http://localhost:8000/api/v1"
).replace(/\/$/, "");

test("register, create and switch to a team workspace, log out, log back in", async ({
  page,
  request,
}, testInfo) => {
  const stamp = `${Date.now()}${Math.floor(Math.random() * 1000)}`;
  const email = `e2e+${stamp}@example.com`;
  const password = `pw-${stamp}-long`;
  const teamName = `E2E Team ${stamp.slice(-5)}`;

  try {
    await page.goto("/");
    await page.getByRole("link", { name: "Create account" }).click();
    await page.getByLabel("Your name").fill("E2E Tester");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Create account" }).click();

    await expect(page).toHaveURL(/\/workspace$/);
    await expect(page.getByTestId("current-workspace")).toHaveText("E2E Tester's workspace");
    await expect(page.getByTestId("identity")).toHaveText("E2E Tester");
    await page.screenshot({ path: testInfo.outputPath("personal-workspace.png"), fullPage: true });

    await page.getByRole("button", { name: "New team workspace" }).click();
    await page.getByRole("dialog").getByLabel("Name").fill(teamName);
    await page.getByRole("dialog").getByRole("button", { name: "Create" }).click();
    await expect(page.getByTestId("current-workspace")).toHaveText(teamName);
    await expect(page.getByText(/Team workspace · Owner/)).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath("team-workspace.png"), fullPage: true });

    const switcher = page.getByTestId("workspace-switcher");
    await switcher.selectOption({ label: "E2E Tester's workspace" });
    await expect(page.getByTestId("current-workspace")).toHaveText("E2E Tester's workspace");
    await switcher.selectOption({ label: `${teamName} (team)` });
    await expect(page.getByTestId("current-workspace")).toHaveText(teamName);

    await page.getByRole("button", { name: "Log out" }).click();
    await expect(page.getByRole("link", { name: "Sign in" })).toBeVisible();

    await page.getByRole("link", { name: "Sign in" }).click();
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/workspace$/);
    // Logging out forgets the last workspace, so you land in your personal one;
    // both workspaces are still in the switcher.
    await expect(page.getByTestId("current-workspace")).toHaveText("E2E Tester's workspace");
    await expect(switcher.locator("option")).toHaveCount(2);
  } finally {
    // Clean up the throwaway account (also deletes its workspaces).
    const loginResp = await request.post(`${API_BASE_URL}/auth/jwt/login`, {
      form: { username: email, password },
    });
    if (loginResp.ok()) {
      const { access_token } = (await loginResp.json()) as { access_token: string };
      await request.delete(`${API_BASE_URL}/users/me`, {
        headers: { Authorization: `Bearer ${access_token}` },
      });
    }
  }
});

test("continue as guest, and stay the same guest after a refresh", async ({ page }, testInfo) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Try as guest" }).click();
  await expect(page).toHaveURL(/\/workspace$/);
  await expect(page.getByTestId("identity")).toHaveText("Guest");
  await expect(page.getByTestId("current-workspace")).toHaveText("Guest workspace");
  const guestId = await page.evaluate(() => sessionStorage.getItem("aad.guestSessionId"));
  expect(guestId).toMatch(/^[0-9a-f-]{36}$/);
  await page.screenshot({ path: testInfo.outputPath("guest-workspace.png"), fullPage: true });

  await page.reload();
  await expect(page.getByTestId("identity")).toHaveText("Guest");
  expect(await page.evaluate(() => sessionStorage.getItem("aad.guestSessionId"))).toBe(guestId);
});

test("wrong password shows an error", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill(`nobody+${Date.now()}@example.com`);
  await page.getByLabel("Password").fill("definitely-wrong");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page).toHaveURL(/\/login$/);
});
