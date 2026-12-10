import { expect, test, type APIRequestContext } from "@playwright/test";

// Phase 5: the owner invites a member by link; the member joins from a logged-out window,
// can ask but not upload; the owner removes them; the used link is refused.
// Creates two throwaway accounts and deletes them at the end.

const API_BASE_URL = (
  process.env.E2E_API_BASE_URL ??
  process.env.NEXT_PUBLIC_API_BASE_URL ??
  "http://localhost:8000/api/v1"
).replace(/\/$/, "");

async function token(request: APIRequestContext, email: string, password: string) {
  const resp = await request.post(`${API_BASE_URL}/auth/jwt/login`, {
    form: { username: email, password },
  });
  if (!resp.ok()) return null;
  return ((await resp.json()) as { access_token: string }).access_token;
}

test("invite a member by link, member can't upload, owner removes them", async ({
  browser,
  request,
}, testInfo) => {
  test.setTimeout(90_000);
  const stamp = `${Date.now()}${Math.floor(Math.random() * 1000)}`;
  const password = `pw-${stamp}-long`;
  const ownerEmail = `e2e+${stamp}-owner@example.com`;
  const memberEmail = `e2e+${stamp}-member@example.com`;
  const teamName = `E2E Invite Team ${stamp.slice(-5)}`;

  const ownerCtx = await browser.newContext();
  const memberCtx = await browser.newContext(); // a separate, logged-out "private window"
  try {
    // Owner: account + team via the API, then sign in through the UI.
    const reg = await request.post(`${API_BASE_URL}/auth/register`, {
      data: { email: ownerEmail, password, display_name: "E2E Owner" },
    });
    expect(reg.ok()).toBeTruthy();
    const ownerToken = await token(request, ownerEmail, password);
    const team = await request.post(`${API_BASE_URL}/workspaces`, {
      headers: { Authorization: `Bearer ${ownerToken}` },
      data: { name: teamName },
    });
    expect(team.ok()).toBeTruthy();

    const owner = await ownerCtx.newPage();
    await owner.goto("/login");
    await owner.getByLabel("Email").fill(ownerEmail);
    await owner.getByLabel("Password").fill(password);
    await owner.getByRole("button", { name: "Sign in" }).click();
    await expect(owner).toHaveURL(/\/workspace$/);
    await owner.getByTestId("workspace-switcher").selectOption({ label: `${teamName} (team)` });
    await expect(owner.getByTestId("current-workspace")).toHaveText(teamName);

    // Settings → Invites → member invite → copy the link.
    await owner.getByTestId("workspace-settings-link").click();
    await owner.getByTestId("tab-invites").click();
    await owner.getByTestId("invite-role").selectOption("member");
    await owner.getByTestId("create-invite").click();
    const link = await owner.getByTestId("invite-link").inputValue();
    expect(link).toMatch(/\/invite\/[\w-]{20,}$/);
    await expect(owner.getByTestId("invite-status").first()).toHaveText("Waiting");
    await owner.screenshot({ path: testInfo.outputPath("invite-created.png"), fullPage: true });
    const invitePath = new URL(link).pathname;

    // Member: open the link logged out, create an account, come back, join.
    const member = await memberCtx.newPage();
    await member.goto(invitePath);
    await expect(member.getByTestId("invite-title")).toHaveText(`Join ${teamName}`);
    await expect(member.getByText("E2E Owner invited you as a member.")).toBeVisible();
    await member.getByTestId("invite-register").click();
    await member.getByLabel("Your name").fill("E2E Member");
    await member.getByLabel("Email").fill(memberEmail);
    await member.getByLabel("Password").fill(password);
    await member.getByRole("button", { name: "Create account" }).click();
    await expect(member).toHaveURL(new RegExp(`${invitePath}$`));
    await member.getByTestId("accept-invite").click();

    await expect(member).toHaveURL(/\/workspace$/);
    await expect(member.getByTestId("current-workspace")).toHaveText(teamName);
    await expect(member.getByText(/Team workspace · Member · 2 members/)).toBeVisible();
    await expect(member.getByTestId("dropzone")).toHaveCount(0); // members can't upload
    await expect(member.getByRole("textbox", { name: /question/i })).toBeVisible(); // can ask
    await member.screenshot({ path: testInfo.outputPath("member-view.png"), fullPage: true });

    // Owner: the member is listed; remove them.
    await owner.getByTestId("tab-members").click();
    await owner.reload();
    await expect(owner.getByTestId("member-row")).toHaveCount(2);
    await owner
      .getByTestId("member-row")
      .filter({ hasText: "E2E Member" })
      .getByTestId("remove-member")
      .click();
    await expect(owner.getByTestId("member-row")).toHaveCount(1);

    // Member: a refresh shows the access is gone.
    await member.reload();
    await expect(member.getByTestId("workspace-notice")).toHaveText(
      "You no longer have access to that workspace.",
    );
    await expect(member.getByTestId("current-workspace")).toHaveText("E2E Member's workspace");

    // The same link again.
    await member.goto(invitePath);
    await expect(member.getByTestId("invite-error")).toHaveText(
      "This invite has already been used.",
    );
  } finally {
    await ownerCtx.close();
    await memberCtx.close();
    for (const email of [memberEmail, ownerEmail]) {
      const t = await token(request, email, password);
      if (t) {
        await request.delete(`${API_BASE_URL}/users/me`, {
          headers: { Authorization: `Bearer ${t}` },
        });
      }
    }
  }
});
