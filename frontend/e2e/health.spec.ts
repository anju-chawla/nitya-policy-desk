import { expect, test } from "@playwright/test";

test("landing page shows the API as healthy with pgvector", async ({ page }, testInfo) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

  const status = page.getByTestId("health-status");
  await expect(status).toContainText("API healthy", { timeout: 15_000 });
  await expect(status).toContainText(/pgvector \d+\.\d+/);

  // Saved for the phase test log.
  await page.screenshot({ path: testInfo.outputPath("landing.png"), fullPage: true });
});
