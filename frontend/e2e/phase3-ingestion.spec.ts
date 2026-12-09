import { expect, test } from "@playwright/test";

// Phase 3: an uploaded file is processed in the background (Queued → Processing… → Ready),
// and a scanned PDF (no selectable text) fails with a clear message and no Retry button.
// Runs as a guest and deletes its files at the end.

const POLICY_TXT = Buffer.from(
  "Leave policy. Employees get 20 days of paid leave per year. " +
    "Unused leave carries over for one year. Requests go to your manager two weeks ahead.\n",
);

// A valid one-page PDF with no text at all, like a scanned page.
function blankPdf(): Buffer {
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << >> >>",
  ];
  let out = "%PDF-1.4\n";
  const offsets: number[] = [];
  objects.forEach((body, i) => {
    offsets.push(out.length);
    out += `${i + 1} 0 obj\n${body}\nendobj\n`;
  });
  const xref = out.length;
  out += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (const off of offsets)
    out += `${String(off).padStart(10, "0")} 00000 n \n`;
  out += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(out, "latin1");
}

test("a text file becomes Ready; a scanned PDF fails politely", async ({
  page,
}, testInfo) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Try as guest" }).click();
  await expect(page.getByTestId("identity")).toHaveText("Guest");

  await page.getByTestId("file-input").setInputFiles({
    name: "leave-policy.txt",
    mimeType: "text/plain",
    buffer: POLICY_TXT,
  });
  const ready = page
    .getByTestId("document-row")
    .filter({ hasText: "leave-policy.txt" });
  await expect(ready.getByTestId("status-badge")).toHaveText("Ready", {
    timeout: 90_000,
  });

  await page.getByTestId("file-input").setInputFiles({
    name: "scanned.pdf",
    mimeType: "application/pdf",
    buffer: blankPdf(),
  });
  const scanned = page
    .getByTestId("document-row")
    .filter({ hasText: "scanned.pdf" });
  await expect(scanned.getByTestId("status-badge")).toHaveText("Failed", {
    timeout: 60_000,
  });
  await expect(scanned.getByTestId("document-error")).toHaveText(
    "No readable text (scanned documents aren't supported).",
  );
  await expect(scanned.getByRole("button", { name: /^Retry / })).toHaveCount(0);
  await page.screenshot({
    path: testInfo.outputPath("ingestion.png"),
    fullPage: true,
  });

  for (const row of [ready, scanned]) {
    await row.getByRole("button", { name: /^Delete / }).click();
    await row.getByRole("button", { name: "Delete", exact: true }).click();
    await expect(row).toHaveCount(0);
  }
});
