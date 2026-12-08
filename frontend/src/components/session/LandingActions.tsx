"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useSession } from "@/components/session/SessionProvider";
import { ApiError } from "@/lib/api/client";

const primary = "rounded-md bg-zinc-900 px-4 py-2 font-medium text-white disabled:opacity-60";
const secondary = "rounded-md border border-zinc-300 bg-white px-4 py-2 font-medium";

export function LandingActions() {
  const { session, continueAsGuest } = useSession();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (session.status === "loading") return null;
  if (session.status === "user" || session.status === "guest") {
    return (
      <Link href="/workspace" className={`${primary} self-start`}>
        Open your workspace
      </Link>
    );
  }

  async function onGuest() {
    setBusy(true);
    setError(null);
    try {
      await continueAsGuest();
      router.push("/workspace");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't start a guest session.");
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      {session.notice && <p className="text-sm text-amber-700">{session.notice}</p>}
      <div className="flex flex-wrap gap-3">
        <Link href="/register" className={primary}>
          Create account
        </Link>
        <Link href="/login" className={secondary}>
          Sign in
        </Link>
        <button type="button" onClick={onGuest} disabled={busy} className={secondary}>
          {busy ? "Starting…" : "Try as guest"}
        </button>
      </div>
      {error && (
        <p role="alert" className="text-sm text-red-700">
          {error}
        </p>
      )}
      <p className="text-sm text-zinc-500">
        Guests get a temporary workspace that is deleted 15 minutes after they leave.
      </p>
    </div>
  );
}
