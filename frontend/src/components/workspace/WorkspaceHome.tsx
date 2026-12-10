"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { useSession } from "@/components/session/SessionProvider";
import { ChatPanel } from "@/components/chat/ChatPanel";
import { DocumentsPanel } from "@/components/documents/DocumentsPanel";
import { AppHeader } from "@/components/workspace/AppHeader";

const ROLE_LABEL = {
  owner: "Owner",
  admin: "Admin",
  member: "Member",
} as const;

export function WorkspaceHome() {
  const { session, refreshGuest } = useSession();
  const router = useRouter();

  useEffect(() => {
    if (session.status === "anonymous") router.replace("/");
  }, [session.status, router]);

  if (session.status !== "user" && session.status !== "guest") {
    return <p className="mx-auto px-6 py-24 text-zinc-500">Loading…</p>;
  }

  let title: string;
  let details: string;
  let canUpload: boolean;
  if (session.status === "user") {
    const ws = session.workspaces.find(
      (w) => w.id === session.currentWorkspaceId,
    );
    title = ws?.name ?? "Workspace";
    details = ws
      ? `${ws.kind === "team" ? "Team" : "Personal"} workspace · ${ROLE_LABEL[ws.role]} · ${ws.member_count} member${ws.member_count === 1 ? "" : "s"}`
      : "";
    canUpload = ws?.role === "owner" || ws?.role === "admin";
  } else {
    const { guest } = session;
    title = "Guest workspace";
    details = `Up to ${guest.limits.files} files and ${guest.limits.questions} questions. Deleted 15 minutes after you leave. Log in to keep them.`;
    canUpload = true;
  }

  return (
    <>
      <AppHeader />
      <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-4 px-6 py-10">
        <h1
          data-testid="current-workspace"
          className="text-2xl font-semibold tracking-tight"
        >
          {title}
        </h1>
        <p className="text-zinc-600">{details}</p>
        {session.status === "user" && session.notice && (
          <p
            role="status"
            data-testid="workspace-notice"
            className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900"
          >
            {session.notice}
          </p>
        )}
        <DocumentsPanel
          key={session.currentWorkspaceId}
          workspaceId={session.currentWorkspaceId}
          canUpload={canUpload}
          isGuest={session.status === "guest"}
          onUsageChange={session.status === "guest" ? refreshGuest : undefined}
        />
        <ChatPanel
          key={`chat-${session.currentWorkspaceId}`}
          workspaceId={session.currentWorkspaceId}
          isGuest={session.status === "guest"}
          questionLimit={
            session.status === "guest" ? session.guest.limits.questions : null
          }
          onUsageChange={session.status === "guest" ? refreshGuest : undefined}
        />
      </main>
    </>
  );
}
