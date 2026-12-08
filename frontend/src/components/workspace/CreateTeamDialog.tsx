"use client";

import { useRef, useState } from "react";

import { useSession } from "@/components/session/SessionProvider";
import { ApiError } from "@/lib/api/client";

export function CreateTeamDialog() {
  const { createTeam } = useSession();
  const dialog = useRef<HTMLDialogElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function open() {
    setError(null);
    dialog.current?.showModal();
  }

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formEl = event.currentTarget;
    const name = String(new FormData(formEl).get("name") ?? "").trim();
    if (!name) {
      setError("Give the workspace a name.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await createTeam(name);
      formEl.reset();
      dialog.current?.close();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't create the workspace.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <button
        type="button"
        onClick={open}
        className="rounded-md border border-zinc-300 bg-white px-3 py-1.5 text-sm font-medium"
      >
        New team workspace
      </button>
      <dialog
        ref={dialog}
        aria-labelledby="create-team-title"
        className="m-auto w-full max-w-sm rounded-lg p-6 shadow-xl backdrop:bg-black/30"
      >
        <form onSubmit={onSubmit} className="flex flex-col gap-4">
          <h2 id="create-team-title" className="text-lg font-semibold">
            Create a team workspace
          </h2>
          <p className="text-sm text-zinc-600">
            Documents in a team workspace are shared with its members. Your chats stay private.
          </p>
          <label className="text-sm font-medium">
            Name
            <input
              name="name"
              type="text"
              required
              maxLength={80}
              autoFocus
              className="mt-1 w-full rounded-md border border-zinc-300 px-3 py-2 focus:border-zinc-500 focus:outline-none"
            />
          </label>
          {error && (
            <p role="alert" className="text-sm text-red-700">
              {error}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => dialog.current?.close()}
              className="rounded-md px-3 py-1.5 text-sm font-medium text-zinc-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busy}
              className="rounded-md bg-zinc-900 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-60"
            >
              {busy ? "Creating…" : "Create"}
            </button>
          </div>
        </form>
      </dialog>
    </>
  );
}
