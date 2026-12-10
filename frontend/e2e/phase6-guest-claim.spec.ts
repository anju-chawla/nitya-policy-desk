import { expect, test } from "@playwright/test";

// Phase 6: a guest's usage meter, then "Create account" in the same tab keeps the guest's
// document and conversation in the new personal workspace. Deletes the account at the end.

const API_BASE_URL = (
  process.env.E2E_API_BASE_URL ??
  process.env.NEXT_PUBLIC_API_BASE_URL ??
  "http://localhost:8000/api/v1"
).replace(/\/$/, "");

const POLICY_TXT = Buffer.from(
  "Travel policy. Economy class is used for flights under six hours. " +
    "Claims are filed within 30 days of the trip.\n",
);

test("guest usage meter, then sign up and keep the guest's files", async ({
  page,
  request,
}, testInfo) => {
  test.setTimeout(180_000);
  const stamp = `${Date.now()}${Math.floor(Math.random() * 1000)}`;
  const email = `e2e+${stamp}@example.com`;
  const password = `pw-${stamp}-long`;

  try {
    await page.goto("/");
    await page.getByRole("button", { name: "Try as guest" }).click();
    await expect(page.getByTestId("guest-usage")).toHaveText(/0 of \d+ files · 0 of \d+ questions/);

    await page.getByTestId("file-input").setInputFiles({
      name: "travel-policy.txt",
      mimeType: "text/plain",
      buffer: POLICY_TXT,
    });
    const row = page.getByTestId("document-row").filter({ hasText: "travel-policy.txt" });
    await expect(row.getByTestId("status-badge")).toHaveText("Ready", { timeout: 90_000 });
    await expect(page.getByTestId("guest-usage")).toContainText("1 of 3 files");

    await page.getByLabel("Your question").fill("When are travel claims due?");
    await page.getByRole("button", { name: "Ask" }).click();
    await expect(page.getByTestId("assistant-message").last()).not.toBeEmpty({
      timeout: 60_000,
    });
    await expect(page.getByTestId("guest-usage")).toHaveText("1 of 3 files · 1 of 20 questions");
    await page.screenshot({ path: testInfo.outputPath("guest-usage.png"), fullPage: true });

    await page.getByRole("link", { name: "Create account" }).click();
    await page.getByLabel("Your name").fill("E2E Claimer");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Create account" }).click();

    await expect(page).toHaveURL(/\/workspace$/);
    await expect(page.getByTestId("current-workspace")).toHaveText("E2E Claimer's workspace");
    await expect(page.getByTestId("workspace-notice")).toHaveText(
      "We kept your 1 document and 1 conversation.",
    );
    await expect(
      page.getByTestId("document-row").filter({ hasText: "travel-policy.txt" }),
    ).toBeVisible();
    await expect(
      page
        .getByTestId("conversation-list")
        .getByRole("button", { name: "When are travel claims due?", exact: true }),
    ).toBeVisible();
    // The tab is no longer a guest.
    expect(await page.evaluate(() => sessionStorage.getItem("aad.guestSessionId"))).toBeNull();
    await page.screenshot({ path: testInfo.outputPath("claimed.png"), fullPage: true });
  } finally {
    const loginResp = await request.post(`${API_BASE_URL}/auth/jwt/login`, {
      form: { username: email, password },
    });
    if (loginResp.ok()) {
      const { access_token } = (await loginResp.json()) as { access_token: string };
      // Deleting the account deletes its workspaces and their stored files.
      await request.delete(`${API_BASE_URL}/users/me`, {
        headers: { Authorization: `Bearer ${access_token}` },
      });
    }
  }
});
