import { expect, test } from "@playwright/test";

// Phase 4: ask a question, watch the answer stream in with a citation, open the citation,
// get the fixed reply for an unrelated question, and find the chat again after a refresh.
// Runs as a guest and deletes its file at the end.

const POLICY_TXT = Buffer.from(
  "Leave policy. Employees get 20 days of paid leave per year. " +
    "Unused leave carries over for one year. Requests go to your manager two weeks ahead.\n",
);

test("ask a question and get a cited, streamed answer", async ({
  page,
}, testInfo) => {
  test.setTimeout(180_000);
  await page.goto("/");
  await page.getByRole("button", { name: "Try as guest" }).click();
  await expect(page.getByTestId("identity")).toHaveText("Guest");

  await page.getByTestId("file-input").setInputFiles({
    name: "leave-policy.txt",
    mimeType: "text/plain",
    buffer: POLICY_TXT,
  });
  const row = page
    .getByTestId("document-row")
    .filter({ hasText: "leave-policy.txt" });
  await expect(row.getByTestId("status-badge")).toHaveText("Ready", {
    timeout: 90_000,
  });

  await page
    .getByLabel("Your question")
    .fill("How many days of paid leave do employees get?");
  await page.getByRole("button", { name: "Ask" }).click();
  const answer = page.getByTestId("assistant-message").last();
  await expect(answer).toContainText("20", { timeout: 60_000 });
  const chip = answer.getByTestId("citation-chip").first();
  // The chip shows the policy title (no extension) and the section.
  await expect(chip).toContainText("leave-policy, §", { timeout: 60_000 });
  // Markdown bold is shown as bold, never as literal asterisks.
  await expect(answer).not.toContainText("**");
  await chip.click();
  await expect(answer.getByTestId("citation-snippet")).toContainText(
    "20 days of paid leave",
  );
  await expect(page.getByTestId("questions-left")).toHaveText(
    /\d+ of \d+ questions left/,
  );
  await page.screenshot({
    path: testInfo.outputPath("answer.png"),
    fullPage: true,
  });

  await page.getByLabel("Your question").fill("What's the capital of France?");
  await page.getByRole("button", { name: "Ask" }).click();
  await expect(page.getByTestId("assistant-message").last()).toContainText(
    "I couldn't find this in your documents.",
    { timeout: 60_000 },
  );

  await page.reload();
  await expect(page.getByTestId("identity")).toHaveText("Guest");
  const conversation = page
    .getByTestId("conversation-list")
    .getByRole("button", {
      name: "How many days of paid leave do employees get?",
      exact: true,
    });
  await expect(conversation).toBeVisible();
  await conversation.click();
  await expect(page.getByTestId("user-message")).toHaveCount(2);
  await expect(
    page
      .getByTestId("assistant-message")
      .first()
      .getByTestId("citation-chip")
      .first(),
  ).toBeVisible();

  await row.getByRole("button", { name: /^Delete / }).click();
  await row.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(row).toHaveCount(0);
});
