// Records the README demo: a guest loads the sample policy pack and asks a question.
// Uses the guest flow, so no name or email appears in the recording.
//
//   E2E_BASE_URL=<site> node scripts/record-demo.mjs [out-dir]
//
// Writes demo.webm to out-dir (default demo-out/). Convert it to docs/assets/demo.gif with
// ffmpeg (see the record-demo job in .github/workflows/live-smoke.yml).
import { mkdir, rename, rm } from "node:fs/promises";
import path from "node:path";
import { chromium } from "@playwright/test";

const base = process.env.E2E_BASE_URL;
if (!base) throw new Error("Set E2E_BASE_URL to the site URL");
const outDir = path.resolve(process.argv[2] ?? "demo-out");
const size = { width: 1280, height: 800 };
const pause = (page, ms) => page.waitForTimeout(ms);

await rm(outDir, { recursive: true, force: true });
await mkdir(outDir, { recursive: true });
const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: size,
  recordVideo: { dir: outDir, size },
  colorScheme: "light",
});
const page = await context.newPage();
page.setDefaultTimeout(90_000);

try {
  await page.goto(base);
  await pause(page, 1500);
  await page.getByRole("button", { name: "Try as guest" }).click();
  await page.getByTestId("documents-empty").waitFor();
  await pause(page, 1000);

  await page.getByTestId("load-sample-pack").click();
  const rows = page.getByTestId("document-row");
  for (let i = 0; i < 3; i++) {
    await rows.nth(i).getByText("Ready").waitFor({ timeout: 180_000 });
  }
  await pause(page, 1000);

  await page.getByRole("button", { name: "What is the hotel limit in metro cities?" }).click();
  await pause(page, 600);
  await page.getByRole("button", { name: "Ask" }).click();
  const answer = page.getByTestId("assistant-message").last();
  await answer.getByTestId("copy-answer").waitFor();
  await answer.getByTestId("copy-answer").scrollIntoViewIfNeeded();
  await pause(page, 1500);
  await answer.getByTestId("citation-chip").first().hover();
  await pause(page, 3000);
} finally {
  const video = page.video();
  await context.close();
  await browser.close();
  if (video) await rename(await video.path(), path.join(outDir, "demo.webm"));
}
console.log(`Saved ${path.join(outDir, "demo.webm")}`);
