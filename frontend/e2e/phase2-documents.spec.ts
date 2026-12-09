import { expect, test, type Page } from "@playwright/test";

// Phase 2: upload (drag-and-drop and file picker), list, delete; content checks; guest limit.
// Creates a throwaway account and deletes it (and its files) at the end.

const API_BASE_URL = (
  process.env.E2E_API_BASE_URL ??
  process.env.NEXT_PUBLIC_API_BASE_URL ??
  "http://localhost:8000/api/v1"
).replace(/\/$/, "");

const POLICY_TXT = Buffer.from("Employees get 20 days of paid leave per year.\n");
const FAKE_PDF = Buffer.concat([Buffer.from("MZ"), Buffer.alloc(200)]); // an .exe renamed to .pdf

async function dropFile(page: Page, name: string, content: Buffer, mime: string) {
  const dataTransfer = await page.evaluateHandle(
    ({ name, bytes, mime }) => {
      const dt = new DataTransfer();
      dt.items.add(new File([new Uint8Array(bytes)], name, { type: mime }));
      return dt;
    },
    { name, bytes: Array.from(content), mime },
  );
  await page.getByTestId("dropzone").dispatchEvent("drop", { dataTransfer });
}

test("upload by drag-and-drop in a team workspace, reject a fake PDF, delete", async ({
  page,
  request,
}, testInfo) => {
  const stamp = `${Date.now()}${Math.floor(Math.random() * 1000)}`;
  const email = `e2e+${stamp}@example.com`;
  const password = `pw-${stamp}-long`;
  const fileName = `leave-policy-${stamp.slice(-5)}.txt`;

  try {
    await page.goto("/register");
    await page.getByLabel("Your name").fill("E2E Docs");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Create account" }).click();
    await expect(page.getByTestId("current-workspace")).toHaveText("E2E Docs's workspace");

    await page.getByRole("button", { name: "New team workspace" }).click();
    await page
      .getByRole("dialog")
      .getByLabel("Name")
      .fill(`Docs Team ${stamp.slice(-5)}`);
    await page.getByRole("dialog").getByRole("button", { name: "Create" }).click();
    await expect(page.getByText(/Team workspace · Owner/)).toBeVisible();
    await expect(page.getByTestId("files-usage")).toHaveText("0 of 50 files");

    await dropFile(page, fileName, POLICY_TXT, "text/plain");
    const row = page.getByTestId("document-row").filter({ hasText: fileName });
    await expect(row).toBeVisible({ timeout: 15_000 });
    await expect(row).toContainText("uploaded by E2E Docs");
    // Phase 3 processes the file right away, so any post-upload state is fine here.
    await expect(row.getByTestId("status-badge")).toHaveText(/Queued|Processing…|Ready|Failed/);
    await expect(page.getByTestId("files-usage")).toHaveText("1 of 50 files");
    await page.screenshot({ path: testInfo.outputPath("uploaded.png"), fullPage: true });

    await page.getByTestId("file-input").setInputFiles({
      name: "test.pdf",
      mimeType: "application/pdf",
      buffer: FAKE_PDF,
    });
    const failed = page.getByTestId("upload-row").filter({ hasText: "test.pdf" });
    await expect(failed.getByRole("alert")).toContainText("isn't a real PDF");
    await page.screenshot({ path: testInfo.outputPath("fake-pdf-rejected.png"), fullPage: true });

    await row.getByRole("button", { name: `Delete ${fileName}` }).click();
    await row.getByRole("button", { name: "Delete", exact: true }).click();
    await expect(row).toHaveCount(0);
    await expect(page.getByTestId("files-usage")).toHaveText("0 of 50 files");
  } finally {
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

test("a guest can upload 3 files and gets a clear message on the 4th", async ({
  page,
}, testInfo) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Try as guest" }).click();
  await expect(page.getByTestId("identity")).toHaveText("Guest");
  await expect(page.getByTestId("files-usage")).toHaveText("0 of 3 files");

  for (let i = 1; i <= 3; i++) {
    await page.getByTestId("file-input").setInputFiles({
      name: `guest-${i}.txt`,
      mimeType: "text/plain",
      buffer: Buffer.from(`Guest policy file number ${i}\n`),
    });
    await expect(page.getByTestId("files-usage")).toHaveText(`${i} of 3 files`);
  }
  await expect(page.getByTestId("document-row").first()).toContainText("uploaded by You (guest)");

  await page.getByTestId("file-input").setInputFiles({
    name: "guest-4.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("One file too many\n"),
  });
  await expect(page.getByTestId("upload-row").getByRole("alert")).toContainText(
    "Guests can upload 3 files",
  );
  await page.screenshot({ path: testInfo.outputPath("guest-limit.png"), fullPage: true });

  // Clean up the guest's files.
  for (let i = 0; i < 3; i++) {
    const row = page.getByTestId("document-row").first();
    await row.getByRole("button", { name: /^Delete / }).click();
    await row.getByRole("button", { name: "Delete", exact: true }).click();
    await expect(page.getByTestId("files-usage")).toHaveText(`${2 - i} of 3 files`);
  }
});
