// Typed wrappers for backend routes. Everything goes through apiFetch (client.ts).

import { apiFetch, apiUpload } from "@/lib/api/client";
import type {
  DocumentItem,
  DocumentList,
  GuestSessionCreated,
  GuestSessionInfo,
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
export const deleteDocument = (workspaceId: string, documentId: string) =>
  apiFetch<null>(`/workspaces/${workspaceId}/documents/${documentId}`, { method: "DELETE" });
