"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useSession } from "@/components/session/SessionProvider";
import { ApiError } from "@/lib/api/client";

type Mode = "login" | "register";

const COPY: Record<
  Mode,
  { title: string; submit: string; switchText: string; switchHref: string; switchLabel: string }
> = {
  login: {
    title: "Sign in",
    submit: "Sign in",
    switchText: "New here?",
    switchHref: "/register",
    switchLabel: "Create an account",
  },
  register: {
    title: "Create your account",
    submit: "Create account",
    switchText: "Already have an account?",
    switchHref: "/login",
    switchLabel: "Sign in",
  },
};

/** Where to go after signing in: ?next= (e.g. back to an invite link), same-site paths only,
 * so a crafted link can't send people elsewhere. Read from the URL at click time, which keeps
 * the page static. */
function nextPath(): string | null {
  const next = new URLSearchParams(window.location.search).get("next");
  return next && next.startsWith("/") && !next.startsWith("//") ? next : null;
}

export function AuthForm({ mode }: { mode: Mode }) {
  const { login, register } = useSession();
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const copy = COPY[mode];

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "").trim();
    const password = String(form.get("password") ?? "");
    const displayName = String(form.get("display_name") ?? "").trim() || null;
    setBusy(true);
    setError(null);
    try {
      if (mode === "login") await login(email, password);
      else await register(email, password, displayName);
      router.push(nextPath() ?? "/workspace");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong. Please try again.");
      setBusy(false);
    }
  }

  const inputClass =
    "mt-1 w-full rounded-md border border-zinc-300 bg-white px-3 py-2 focus:border-zinc-500 focus:outline-none";

  return (
    <main className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center gap-6 px-6 py-24">
      <h1 className="text-2xl font-semibold tracking-tight">{copy.title}</h1>
      <form onSubmit={onSubmit} className="flex flex-col gap-4" noValidate={false}>
        {mode === "register" && (
          <label className="text-sm font-medium">
            Your name <span className="font-normal text-zinc-500">(optional)</span>
            <input
              name="display_name"
              type="text"
              maxLength={100}
              autoComplete="name"
              className={inputClass}
            />
          </label>
        )}
        <label className="text-sm font-medium">
          Email
          <input name="email" type="email" required autoComplete="email" className={inputClass} />
        </label>
        <label className="text-sm font-medium">
          Password
          <input
            name="password"
            type="password"
            required
            minLength={mode === "register" ? 8 : undefined}
            autoComplete={mode === "register" ? "new-password" : "current-password"}
            className={inputClass}
          />
          {mode === "register" && (
            <span className="mt-1 block text-xs font-normal text-zinc-500">
              At least 8 characters.
            </span>
          )}
        </label>
        {error && (
          <p role="alert" className="text-sm text-red-700">
            {error}
          </p>
        )}
        <button
          type="submit"
          disabled={busy}
          className="rounded-md bg-zinc-900 px-4 py-2 font-medium text-white disabled:opacity-60"
        >
          {busy ? "Please wait…" : copy.submit}
        </button>
      </form>
      <p className="text-sm text-zinc-600">
        {copy.switchText}{" "}
        <Link
          href={copy.switchHref}
          onClick={(e) => {
            const next = nextPath();
            if (next) {
              e.preventDefault();
              router.push(`${copy.switchHref}?next=${encodeURIComponent(next)}`);
            }
          }}
          className="font-medium text-zinc-900 underline"
        >
          {copy.switchLabel}
        </Link>
      </p>
    </main>
  );
}
