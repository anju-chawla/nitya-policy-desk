// Typed wrappers for backend routes. Everything goes through apiFetch (client.ts).

import { apiFetch, apiFetchBlob, apiUpload } from "@/lib/api/client";
import type {
  ConversationDetail,
  ConversationList,
  ConversationSummary,
  DocumentItem,
  DocumentList,
  GuestClaimResult,
  GuestSessionCreated,
  GuestSessionInfo,
  Invite,
  InviteAccepted,
  InviteCreated,
  InvitePreview,
  InviteRole,
  Member,
  TokenResponse,
  User,
  WorkspaceDetail,
  WorkspaceSummary,
} from "@/types/api";

const json = (body: unknown): RequestInit => ({
  body: JSON.stringify(body),
  headers: { "Content-Type": "application/json" },
});

export const register = (email: string, password: string, displayName: string | null) =>
  apiFetch<User>("/auth/register", {
    method: "POST",
    ...json({ email, password, display_name: displayName }),
  });

export const login = (email: string, password: string) =>
  apiFetch<TokenResponse>("/auth/jwt/login", {
    method: "POST",
    body: new URLSearchParams({ username: email, password }),
  });

export const getMe = () => apiFetch<User>("/users/me");
export const deleteMe = () => apiFetch<null>("/users/me", { method: "DELETE" });

export const listWorkspaces = () =>
  apiFetch<{ items: WorkspaceSummary[] }>("/workspaces").then((r) => r.items);
export const getWorkspace = (id: string) => apiFetch<WorkspaceDetail>(`/workspaces/${id}`);
export const createWorkspace = (name: string) =>
  apiFetch<WorkspaceDetail>("/workspaces", { method: "POST", ...json({ name }) });
export const renameWorkspace = (id: string, name: string) =>
  apiFetch<WorkspaceDetail>(`/workspaces/${id}`, { method: "PATCH", ...json({ name }) });
export const deleteWorkspace = (id: string) =>
  apiFetch<null>(`/workspaces/${id}`, { method: "DELETE" });

export const startGuestSession = () =>
  apiFetch<GuestSessionCreated>("/guest/sessions", { method: "POST" });
export const getGuestSession = () => apiFetch<GuestSessionInfo>("/guest/sessions/me");
export const guestHeartbeat = () => apiFetch<null>("/guest/heartbeat", { method: "POST" });
/** Called on every app load: lets the API clean up expired guests (fire and forget). */
export const appOpen = () => apiFetch<Record<string, never>>("/app/open", { method: "POST" });
/** After login: move this tab's guest files and chats into the user's workspace. */
export const claimGuest = (guestSessionId: string, targetWorkspaceId?: string) =>
  apiFetch<GuestClaimResult>("/guest/claim", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Guest-Session-Id": guestSessionId },
    body: JSON.stringify(targetWorkspaceId ? { target_workspace_id: targetWorkspaceId } : {}),
  });

export const listDocuments = (workspaceId: string) =>
  apiFetch<DocumentList>(`/workspaces/${workspaceId}/documents`);
export const uploadDocument = (
  workspaceId: string,
  file: File,
  onProgress?: (fraction: number) => void,
) => apiUpload<DocumentItem>(`/workspaces/${workspaceId}/documents`, file, onProgress);
export const retryDocument = (workspaceId: string, documentId: string) =>
  apiFetch<DocumentItem>(`/workspaces/${workspaceId}/documents/${documentId}/retry`, {
    method: "POST",
  });
export const getDocumentFile = (workspaceId: string, documentId: string) =>
  apiFetchBlob(`/workspaces/${workspaceId}/documents/${documentId}/file`);
export const deleteDocument = (workspaceId: string, documentId: string) =>
  apiFetch<null>(`/workspaces/${workspaceId}/documents/${documentId}`, { method: "DELETE" });

export const listConversations = (workspaceId: string, cursor?: string | null) =>
  apiFetch<ConversationList>(
    `/workspaces/${workspaceId}/conversations?limit=50${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`,
  );
export const getConversation = (workspaceId: string, conversationId: string) =>
  apiFetch<ConversationDetail>(`/workspaces/${workspaceId}/conversations/${conversationId}`);
export const renameConversation = (workspaceId: string, conversationId: string, title: string) =>
  apiFetch<ConversationSummary>(`/workspaces/${workspaceId}/conversations/${conversationId}`, {
    method: "PATCH",
    ...json({ title }),
  });
export const deleteConversation = (workspaceId: string, conversationId: string) =>
  apiFetch<null>(`/workspaces/${workspaceId}/conversations/${conversationId}`, {
    method: "DELETE",
  });

export const listMembers = (workspaceId: string) =>
  apiFetch<{ items: Member[] }>(`/workspaces/${workspaceId}/members`).then((r) => r.items);
export const updateMemberRole = (workspaceId: string, userId: string, role: InviteRole) =>
  apiFetch<Member>(`/workspaces/${workspaceId}/members/${userId}`, {
    method: "PATCH",
    ...json({ role }),
  });
export const removeMember = (workspaceId: string, userId: string) =>
  apiFetch<null>(`/workspaces/${workspaceId}/members/${userId}`, {
    method: "DELETE",
  });
export const transferOwnership = (workspaceId: string, userId: string) =>
  apiFetch<WorkspaceDetail>(`/workspaces/${workspaceId}/transfer`, {
    method: "POST",
    ...json({ user_id: userId }),
  });

export const createInvite = (workspaceId: string, role: InviteRole, email: string | null) =>
  apiFetch<InviteCreated>(`/workspaces/${workspaceId}/invites`, {
    method: "POST",
    ...json({ role, email }),
  });
export const listInvites = (workspaceId: string) =>
  apiFetch<{ items: Invite[] }>(`/workspaces/${workspaceId}/invites`).then((r) => r.items);
export const revokeInvite = (workspaceId: string, inviteId: string) =>
  apiFetch<null>(`/workspaces/${workspaceId}/invites/${inviteId}`, {
    method: "DELETE",
  });
export const previewInvite = (token: string) =>
  apiFetch<InvitePreview>(`/invites/${encodeURIComponent(token)}`);
export const acceptInvite = (token: string) =>
  apiFetch<InviteAccepted>(`/invites/${encodeURIComponent(token)}/accept`, {
    method: "POST",
  });
