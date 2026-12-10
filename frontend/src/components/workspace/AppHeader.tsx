"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import { useSession } from "@/components/session/SessionProvider";
import { CreateTeamDialog } from "@/components/workspace/CreateTeamDialog";

const APP_NAME = process.env.NEXT_PUBLIC_APP_NAME ?? "Nitya Policy Docs";

export function AppHeader() {
  const { session, logout, switchWorkspace } = useSession();
  const router = useRouter();

  if (session.status !== "user" && session.status !== "guest") return null;

  return (
    <header className="border-b border-zinc-200 bg-white">
      <div className="mx-auto flex w-full max-w-5xl flex-wrap items-center gap-4 px-6 py-3">
        <Link href="/" className="font-semibold tracking-tight">
          {APP_NAME}
        </Link>

        {session.status === "user" ? (
          <div className="flex items-center gap-2">
            <label htmlFor="workspace-switcher" className="sr-only">
              Workspace
            </label>
            <select
              id="workspace-switcher"
              data-testid="workspace-switcher"
              value={session.currentWorkspaceId}
              onChange={(e) => switchWorkspace(e.target.value)}
              className="rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm"
            >
              {session.workspaces.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                  {w.kind === "team" ? " (team)" : ""}
                </option>
              ))}
            </select>
            <CreateTeamDialog />
            <Link
              href="/workspace/settings"
              data-testid="workspace-settings-link"
              className="rounded-md border border-zinc-300 bg-white px-3 py-1.5 text-sm font-medium"
            >
              Settings
            </Link>
          </div>
        ) : (
          <span data-testid="guest-usage" className="text-sm text-zinc-600">
            {session.guest.files_used} of {session.guest.limits.files} files ·{" "}
            {session.guest.questions_used} of {session.guest.limits.questions} questions
          </span>
        )}

        <div className="ml-auto flex items-center gap-3 text-sm">
          {session.status === "user" ? (
            <>
              <span data-testid="identity" className="text-zinc-700">
                {session.user.display_name ?? session.user.email}
              </span>
              <button
                type="button"
                onClick={() => {
                  logout();
                  router.push("/");
                }}
                className="font-medium text-zinc-900 underline"
              >
                Log out
              </button>
            </>
          ) : (
            <>
              <span
                data-testid="identity"
                className="rounded-full bg-amber-100 px-2 py-0.5 font-medium text-amber-800"
              >
                Guest
              </span>
              <Link
                href="/login"
                data-testid="guest-login"
                className="font-medium text-zinc-900 underline"
              >
                Log in
              </Link>
              <Link href="/register" className="font-medium text-zinc-900 underline">
                Create account
              </Link>
            </>
          )}
        </div>
      </div>
    </header>
  );
}
