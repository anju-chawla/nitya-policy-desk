"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { useSession } from "@/components/session/SessionProvider";
import { ApiError } from "@/lib/api/client";
import * as api from "@/lib/api/endpoints";
import type { InvitePreview } from "@/types/api";

type State =
  | { kind: "loading" }
  | { kind: "ready"; invite: InvitePreview }
  | { kind: "error"; message: string };

export function InviteLanding({ token }: { token: string }) {
  const { session, refreshWorkspaces, logout } = useSession();
  const router = useRouter();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const here = `/invite/${encodeURIComponent(token)}`;

  useEffect(() => {
    let cancelled = false;
    api
      .previewInvite(token)
      .then((invite) => !cancelled && setState({ kind: "ready", invite }))
      .catch((err: unknown) => {
        if (cancelled) return;
        setState({
          kind: "error",
          message: err instanceof ApiError ? err.message : "Couldn't load this invite.",
        });
      });
    return () => {
      cancelled = true;
    };
  }, [token]);

  async function accept() {
    setBusy(true);
    setError(null);
    try {
      const joined = await api.acceptInvite(token);
      await refreshWorkspaces(joined.workspace_id);
      router.push("/workspace");
    } catch (err) {
      if (err instanceof ApiError && err.code === "already_member") {
        router.push("/workspace");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Couldn't join. Please try again.");
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center gap-5 px-6 py-24">
      {state.kind === "loading" && <p className="text-zinc-500">Loading invite…</p>}

      {state.kind === "error" && (
        <>
          <h1 className="text-2xl font-semibold tracking-tight">Invite not available</h1>
          <p role="alert" data-testid="invite-error" className="text-zinc-700">
            {state.message}
          </p>
          <p className="text-sm text-zinc-600">Ask the person who invited you for a new link.</p>
          <Link href="/" className="text-sm font-medium underline">
            Go to the home page
          </Link>
        </>
      )}

      {state.kind === "ready" && (
        <>
          <h1 data-testid="invite-title" className="text-2xl font-semibold tracking-tight">
            Join {state.invite.workspace_name}
          </h1>
          <p className="text-zinc-700">
            {state.invite.inviter_name ?? "Someone"} invited you as{" "}
            {state.invite.role === "admin" ? "an admin" : "a member"}.{" "}
            {state.invite.role === "admin"
              ? "You'll be able to ask questions, upload documents and invite others."
              : "You'll be able to ask questions about the workspace's documents."}{" "}
            Your chats stay private.
          </p>
          {state.invite.email_locked && (
            <p className="text-sm text-zinc-600">
              This invite is for a specific email address. Sign in with that account.
            </p>
          )}

          {session.status === "user" ? (
            <div className="flex flex-col gap-2">
              <button
                type="button"
                data-testid="accept-invite"
                disabled={busy}
                onClick={accept}
                className="rounded-md bg-zinc-900 px-4 py-2 font-medium text-white disabled:opacity-60"
              >
                {busy ? "Joining…" : `Join as ${session.user.display_name ?? session.user.email}`}
              </button>
              <button
                type="button"
                onClick={() => {
                  logout();
                  router.push(`/login?next=${encodeURIComponent(here)}`);
                }}
                className="text-sm text-zinc-600 underline"
              >
                Use a different account
              </button>
            </div>
          ) : session.status === "loading" ? null : (
            <div className="flex gap-3">
              <Link
                href={`/register?next=${encodeURIComponent(here)}`}
                data-testid="invite-register"
                className="rounded-md bg-zinc-900 px-4 py-2 font-medium text-white"
              >
                Create account
              </Link>
              <Link
                href={`/login?next=${encodeURIComponent(here)}`}
                className="rounded-md border border-zinc-300 px-4 py-2 font-medium"
              >
                Sign in
              </Link>
            </div>
          )}
          {error && (
            <p role="alert" className="text-sm text-red-700">
              {error}
            </p>
          )}
        </>
      )}
    </main>
  );
}
