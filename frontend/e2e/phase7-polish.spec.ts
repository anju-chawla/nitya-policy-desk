import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

// Phase 7: a fresh visitor tries it as a guest with the sample policy pack (desktop and phone),
// and the main pages have no critical accessibility problems.

test("guest loads the sample pack and gets a cited answer", async ({ page }, testInfo) => {
  test.setTimeout(240_000);
  await page.goto("/");
  await page.getByRole("button", { name: "Try as guest" }).click();
  await page.getByTestId("load-sample-pack").click();
  const rows = page.getByTestId("document-row");
  await expect(rows).toHaveCount(3, { timeout: 30_000 });
  for (const name of ["Leave", "Travel_and_Expenses", "Hybrid_Work"]) {
    await expect(
      rows.filter({ hasText: `Larkspur_${name}_Policy.pdf` }).getByTestId("status-badge"),
    ).toHaveText("Ready", { timeout: 120_000 });
  }
  await page.getByRole("button", { name: "How many days of annual leave do I get?" }).click();
  await page.getByRole("button", { name: "Ask" }).click();
  const answer = page.getByTestId("assistant-message").last();
  await expect(answer.getByTestId("copy-answer")).toBeVisible({ timeout: 90_000 });
  await expect(answer.getByTestId("citation-chip").first()).toContainText("Larkspur");
  await page.screenshot({ path: testInfo.outputPath("sample-pack.png"), fullPage: true });

  // Each file can be downloaded from its row.
  const downloadStarted = page.waitForEvent("download");
  await rows.first().getByTestId("download-document").click();
  expect((await downloadStarted).suggestedFilename()).toMatch(/^Larkspur_.+\.pdf$/);

  // Clean up: delete the three files (the guest workspace would expire anyway).
  for (let i = 0; i < 3; i++) {
    await rows.first().getByRole("button", { name: /^Delete .+/ }).click();
    await rows.first().getByRole("button", { name: "Delete", exact: true }).click();
  }
  await expect(rows).toHaveCount(0, { timeout: 30_000 });
});

test("main pages have no critical accessibility issues", async ({ page }) => {
  const critical = async (where: string) => {
    const results = await new AxeBuilder({ page }).analyze();
    const bad = results.violations.filter((v) => v.impact === "critical");
    expect(bad.map((v) => `${where}: ${v.id} (${v.nodes.length})`)).toEqual([]);
  };
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Try as guest" })).toBeVisible();
  await critical("landing");
  await page.goto("/login");
  await expect(page.getByLabel("Email")).toBeVisible();
  await critical("login");
  await page.goto("/");
  await page.getByRole("button", { name: "Try as guest" }).click();
  await expect(page.getByTestId("documents-empty")).toBeVisible();
  await critical("guest workspace");
});
