"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { useSession } from "@/components/session/SessionProvider";
import { AppHeader } from "@/components/workspace/AppHeader";
import { ApiError } from "@/lib/api/client";
import * as api from "@/lib/api/endpoints";
import type {
  Invite,
  InviteCreated,
  InviteRole,
  Member,
  Role,
  WorkspaceSummary,
} from "@/types/api";

const ROLE_LABEL: Record<Role, string> = {
  owner: "Owner",
  admin: "Admin",
  member: "Member",
};
const STATUS_LABEL: Record<Invite["status"], string> = {
  pending: "Waiting",
  accepted: "Used",
  revoked: "Cancelled",
  expired: "Expired",
};

const errorText = (err: unknown, fallback: string) =>
  err instanceof ApiError ? err.message : fallback;

const button =
  "rounded-md border border-zinc-300 bg-white px-3 py-1.5 text-sm font-medium disabled:opacity-60";

export function WorkspaceSettings() {
  const { session } = useSession();
  const router = useRouter();
  const [tab, setTab] = useState<"members" | "invites">("members");

  useEffect(() => {
    if (session.status === "anonymous") router.replace("/");
    if (session.status === "guest") router.replace("/workspace");
  }, [session.status, router]);

  if (session.status !== "user") {
    return <p className="mx-auto px-6 py-24 text-zinc-500">Loading…</p>;
  }
  const ws = session.workspaces.find((w) => w.id === session.currentWorkspaceId);
  if (!ws) return <p className="mx-auto px-6 py-24 text-zinc-500">Loading…</p>;
  const isAdmin = ws.role === "owner" || ws.role === "admin";

  return (
    <>
      <AppHeader />
      <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-6 px-6 py-10">
        <div>
          <Link href="/workspace" className="text-sm text-zinc-600 underline">
            ← Back to {ws.name}
          </Link>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight">{ws.name}: settings</h1>
        </div>

        {ws.kind !== "team" ? (
          <p className="text-zinc-600">
            Your personal workspace is just for you. To share documents with other people, create a
            team workspace and invite them from its settings.
          </p>
        ) : (
          <>
            <div role="tablist" className="flex gap-2 border-b border-zinc-200">
              {(["members", ...(isAdmin ? ["invites"] : [])] as const).map((t) => (
                <button
                  key={t}
                  type="button"
                  role="tab"
                  aria-selected={tab === t}
                  data-testid={`tab-${t}`}
                  onClick={() => setTab(t as "members" | "invites")}
                  className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium ${
                    tab === t ? "border-zinc-900 text-zinc-900" : "border-transparent text-zinc-500"
                  }`}
                >
                  {t === "members" ? "Members" : "Invites"}
                </button>
              ))}
            </div>
            {tab === "members" || !isAdmin ? (
              <MembersTab ws={ws} meId={session.user.id} />
            ) : (
              <InvitesTab workspaceId={ws.id} />
            )}
          </>
        )}
      </main>
    </>
  );
}

function MembersTab({ ws, meId }: { ws: WorkspaceSummary; meId: string }) {
  const { refreshWorkspaces } = useSession();
  const router = useRouter();
  const [members, setMembers] = useState<Member[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const isAdmin = ws.role === "owner" || ws.role === "admin";

  const load = useCallback(async () => {
    try {
      setMembers(await api.listMembers(ws.id));
    } catch (err) {
      setError(errorText(err, "Couldn't load the members."));
    }
  }, [ws.id]);

  useEffect(() => {
    let cancelled = false;
    api
      .listMembers(ws.id)
      .then((items) => !cancelled && setMembers(items))
      .catch(
        (err: unknown) => !cancelled && setError(errorText(err, "Couldn't load the members.")),
      );
    return () => {
      cancelled = true;
    };
  }, [ws.id]);

  async function run(action: () => Promise<unknown>, after?: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
      if (after) await after();
      else await load();
    } catch (err) {
      setError(errorText(err, "That didn't work. Please try again."));
    } finally {
      setBusy(false);
    }
  }

  const leave = () =>
    run(
      () => api.removeMember(ws.id, meId),
      async () => {
        await refreshWorkspaces(undefined, `You left ${ws.name}.`);
        router.push("/workspace");
      },
    );

  if (members === null) {
    return error ? (
      <p role="alert" className="text-sm text-red-700">
        {error}
      </p>
    ) : (
      <p className="text-zinc-500">Loading members…</p>
    );
  }

  return (
    <section className="flex flex-col gap-4">
      <table className="w-full text-left text-sm" data-testid="members-table">
        <thead className="text-zinc-500">
          <tr>
            <th className="py-2 font-medium">Name</th>
            <th className="py-2 font-medium">Role</th>
            <th className="py-2 font-medium">Joined</th>
            <th className="py-2" />
          </tr>
        </thead>
        <tbody>
          {members.map((m) => {
            const isMe = m.user_id === meId;
            const editable = isAdmin && m.role !== "owner" && !isMe;
            return (
              <tr key={m.user_id} data-testid="member-row" className="border-t border-zinc-100">
                <td className="py-2">
                  <span className="font-medium">{m.display_name ?? m.email}</span>
                  {isMe && <span className="text-zinc-500"> (you)</span>}
                  {m.display_name && <span className="block text-zinc-500">{m.email}</span>}
                </td>
                <td className="py-2">
                  {editable ? (
                    <select
                      aria-label={`Role for ${m.display_name ?? m.email}`}
                      data-testid="member-role"
                      value={m.role}
                      disabled={busy}
                      onChange={(e) =>
                        run(() =>
                          api.updateMemberRole(ws.id, m.user_id, e.target.value as InviteRole),
                        )
                      }
                      className="rounded-md border border-zinc-300 bg-white px-2 py-1"
                    >
                      <option value="admin">Admin</option>
                      <option value="member">Member</option>
                    </select>
                  ) : (
                    ROLE_LABEL[m.role]
                  )}
                </td>
                <td className="py-2 text-zinc-500">{new Date(m.joined_at).toLocaleDateString()}</td>
                <td className="py-2 text-right">
                  {editable && (
                    <div className="flex justify-end gap-2">
                      {ws.role === "owner" && (
                        <button
                          type="button"
                          disabled={busy}
                          className={button}
                          onClick={() => {
                            const who = m.display_name ?? m.email;
                            if (window.confirm(`Make ${who} the owner? You'll become an admin.`)) {
                              void run(
                                () => api.transferOwnership(ws.id, m.user_id),
                                async () => {
                                  await refreshWorkspaces(ws.id);
                                  await load();
                                },
                              );
                            }
                          }}
                        >
                          Make owner
                        </button>
                      )}
                      <button
                        type="button"
                        data-testid="remove-member"
                        disabled={busy}
                        className={`${button} text-red-700`}
                        onClick={() => run(() => api.removeMember(ws.id, m.user_id))}
                      >
                        Remove
                      </button>
                    </div>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {error && (
        <p role="alert" className="text-sm text-red-700">
          {error}
        </p>
      )}
      {ws.role !== "owner" && (
        <div>
          <button
            type="button"
            data-testid="leave-workspace"
            disabled={busy}
            className={`${button} text-red-700`}
            onClick={leave}
          >
            Leave workspace
          </button>
          <p className="mt-1 text-xs text-zinc-500">Your chats in this workspace are deleted.</p>
        </div>
      )}
      {ws.role === "owner" && (
        <p className="text-xs text-zinc-500">
          Removing someone deletes their chats in this workspace. As the owner, make someone else
          the owner before you can leave.
        </p>
      )}
    </section>
  );
}

function InvitesTab({ workspaceId }: { workspaceId: string }) {
  const [invites, setInvites] = useState<Invite[] | null>(null);
  const [created, setCreated] = useState<InviteCreated | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setInvites(await api.listInvites(workspaceId));
    } catch (err) {
      setError(errorText(err, "Couldn't load the invites."));
    }
  }, [workspaceId]);

  useEffect(() => {
    let cancelled = false;
    api
      .listInvites(workspaceId)
      .then((items) => !cancelled && setInvites(items))
      .catch(
        (err: unknown) => !cancelled && setError(errorText(err, "Couldn't load the invites.")),
      );
    return () => {
      cancelled = true;
    };
  }, [workspaceId]);

  async function onCreate(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const role = String(form.get("role") ?? "member") as InviteRole;
    const email = String(form.get("email") ?? "").trim() || null;
    setBusy(true);
    setError(null);
    setCopied(false);
    try {
      setCreated(await api.createInvite(workspaceId, role, email));
      await load();
    } catch (err) {
      setError(errorText(err, "Couldn't create the invite."));
    } finally {
      setBusy(false);
    }
  }

  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  async function revoke(id: string) {
    setBusy(true);
    setError(null);
    try {
      await api.revokeInvite(workspaceId, id);
      await load();
    } catch (err) {
      setError(errorText(err, "Couldn't cancel the invite."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="flex flex-col gap-6">
      <form onSubmit={onCreate} className="flex flex-wrap items-end gap-3">
        <label className="text-sm font-medium">
          Role
          <select
            name="role"
            data-testid="invite-role"
            defaultValue="member"
            className="mt-1 block rounded-md border border-zinc-300 bg-white px-2 py-1.5"
          >
            <option value="member">Member (can ask questions)</option>
            <option value="admin">Admin (can also upload and invite)</option>
          </select>
        </label>
        <label className="text-sm font-medium">
          Only for this email <span className="font-normal text-zinc-500">(optional)</span>
          <input
            name="email"
            type="email"
            data-testid="invite-email"
            placeholder="name@company.com"
            className="mt-1 block w-64 rounded-md border border-zinc-300 bg-white px-2 py-1.5"
          />
        </label>
        <button
          type="submit"
          data-testid="create-invite"
          disabled={busy}
          className="rounded-md bg-zinc-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-60"
        >
          Create invite link
        </button>
      </form>

      {created && (
        <div className="rounded-md border border-emerald-200 bg-emerald-50 p-4 text-sm">
          <p className="font-medium text-emerald-900">
            Invite link ready. Copy it now: it&apos;s shown only once.
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <input
              readOnly
              data-testid="invite-link"
              value={created.invite_url}
              onFocus={(e) => e.currentTarget.select()}
              className="w-full max-w-xl rounded-md border border-emerald-300 bg-white px-2 py-1.5 font-mono text-xs"
            />
            <button type="button" className={button} onClick={() => copy(created.invite_url)}>
              {copied ? "Copied" : "Copy"}
            </button>
          </div>
          <p className="mt-2 text-emerald-900">
            Single use, {created.role === "admin" ? "admin" : "member"} role
            {created.email ? `, only for ${created.email}` : ""}, expires{" "}
            {new Date(created.expires_at).toLocaleDateString()}. No email is sent: share the link
            yourself.
          </p>
        </div>
      )}

      {error && (
        <p role="alert" className="text-sm text-red-700">
          {error}
        </p>
      )}

      {invites === null ? (
        <p className="text-zinc-500">Loading invites…</p>
      ) : invites.length === 0 ? (
        <p className="text-zinc-500">No invites yet.</p>
      ) : (
        <table className="w-full text-left text-sm" data-testid="invites-table">
          <thead className="text-zinc-500">
            <tr>
              <th className="py-2 font-medium">Role</th>
              <th className="py-2 font-medium">For</th>
              <th className="py-2 font-medium">Status</th>
              <th className="py-2 font-medium">Expires</th>
              <th className="py-2" />
            </tr>
          </thead>
          <tbody>
            {invites.map((inv) => (
              <tr key={inv.id} data-testid="invite-row" className="border-t border-zinc-100">
                <td className="py-2">{inv.role === "admin" ? "Admin" : "Member"}</td>
                <td className="py-2">{inv.email ?? "Anyone with the link"}</td>
                <td className="py-2" data-testid="invite-status">
                  {STATUS_LABEL[inv.status]}
                </td>
                <td className="py-2 text-zinc-500">
                  {new Date(inv.expires_at).toLocaleDateString()}
                </td>
                <td className="py-2 text-right">
                  {inv.status === "pending" && (
                    <button
                      type="button"
                      disabled={busy}
                      className={`${button} text-red-700`}
                      onClick={() => revoke(inv.id)}
                    >
                      Cancel invite
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
