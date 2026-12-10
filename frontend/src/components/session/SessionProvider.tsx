"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { ApiError } from "@/lib/api/client";
import * as api from "@/lib/api/endpoints";
import {
  getGuestId,
  getSavedWorkspaceId,
  getToken,
  setGuestId,
  setSavedWorkspaceId,
  setToken,
} from "@/lib/api/storage";
import type { GuestSessionInfo, User, WorkspaceDetail, WorkspaceSummary } from "@/types/api";

const HEARTBEAT_MS = Number(process.env.NEXT_PUBLIC_GUEST_HEARTBEAT_MS ?? 120_000);

export type Session =
  | { status: "loading" }
  | { status: "anonymous"; notice: string | null }
  | {
      status: "user";
      user: User;
      workspaces: WorkspaceSummary[];
      currentWorkspaceId: string;
      notice: string | null;
    }
  | { status: "guest"; guest: GuestSessionInfo; currentWorkspaceId: string };

type SessionActions = {
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, displayName: string | null) => Promise<void>;
  logout: () => void;
  continueAsGuest: () => Promise<void>;
  createTeam: (name: string) => Promise<WorkspaceDetail>;
  switchWorkspace: (id: string) => void;
  /** Reload the workspace list (after joining or leaving), optionally switching to `selectId`. */
  refreshWorkspaces: (selectId?: string, notice?: string | null) => Promise<void>;
};

const SessionContext = createContext<(SessionActions & { session: Session }) | null>(null);

function pickWorkspace(user: User, workspaces: WorkspaceSummary[]): string {
  const saved = getSavedWorkspaceId();
  if (saved && workspaces.some((w) => w.id === saved)) return saved;
  return user.personal_workspace_id ?? workspaces[0]?.id ?? "";
}

async function loadUser(): Promise<Session> {
  const [user, workspaces] = await Promise.all([api.getMe(), api.listWorkspaces()]);
  const saved = getSavedWorkspaceId();
  // The saved workspace is gone from the list: they were removed (or it was deleted).
  const lost = saved !== null && !workspaces.some((w) => w.id === saved);
  if (lost) setSavedWorkspaceId(null);
  return {
    status: "user",
    user,
    workspaces,
    currentWorkspaceId: pickWorkspace(user, workspaces),
    notice: lost ? "You no longer have access to that workspace." : null,
  };
}

async function loadGuest(): Promise<Session> {
  const guest = await api.getGuestSession();
  return { status: "guest", guest, currentWorkspaceId: guest.workspace_id };
}

/** Rebuilds the session from storage. Expired tokens or guest ids are cleared. */
async function restore(): Promise<Session> {
  if (getToken()) {
    try {
      return await loadUser();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setToken(null);
        return { status: "anonymous", notice: "Your session ended. Please sign in again." };
      }
      throw err;
    }
  }
  if (getGuestId()) {
    try {
      return await loadGuest();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setGuestId(null);
        return { status: "anonymous", notice: "Your guest session expired." };
      }
      throw err;
    }
  }
  return { status: "anonymous", notice: null };
}

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<Session>({ status: "loading" });

  useEffect(() => {
    let cancelled = false;
    restore()
      .catch((err: unknown) => ({
        status: "anonymous" as const,
        notice: err instanceof ApiError ? err.message : "Something went wrong.",
      }))
      .then((s) => {
        if (!cancelled) setSession(s);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Guests ping the API so their session isn't cleaned up while the tab is open.
  const isGuest = session.status === "guest";
  useEffect(() => {
    if (!isGuest) return;
    const timer = window.setInterval(() => {
      api.guestHeartbeat().catch((err: unknown) => {
        if (err instanceof ApiError && err.status === 401) {
          setGuestId(null);
          setSession({ status: "anonymous", notice: "Your guest session expired." });
        }
      });
    }, HEARTBEAT_MS);
    return () => window.clearInterval(timer);
  }, [isGuest]);

  const login = useCallback(async (email: string, password: string) => {
    const { access_token } = await api.login(email, password);
    setToken(access_token);
    setGuestId(null);
    setSession(await loadUser());
  }, []);

  const register = useCallback(
    async (email: string, password: string, displayName: string | null) => {
      await api.register(email, password, displayName);
      await login(email, password);
    },
    [login],
  );

  const logout = useCallback(() => {
    setToken(null);
    setSavedWorkspaceId(null);
    setSession({ status: "anonymous", notice: null });
  }, []);

  const continueAsGuest = useCallback(async () => {
    const existing = getGuestId();
    if (existing) {
      try {
        setSession(await loadGuest());
        return;
      } catch {
        setGuestId(null);
      }
    }
    const created = await api.startGuestSession();
    setGuestId(created.guest_session_id);
    setSession(await loadGuest());
  }, []);

  const createTeam = useCallback(async (name: string) => {
    const created = await api.createWorkspace(name);
    const workspaces = await api.listWorkspaces();
    setSavedWorkspaceId(created.id);
    setSession((prev) =>
      prev.status === "user"
        ? { ...prev, workspaces, currentWorkspaceId: created.id, notice: null }
        : prev,
    );
    return created;
  }, []);

  const switchWorkspace = useCallback((id: string) => {
    setSavedWorkspaceId(id);
    setSession((prev) =>
      prev.status === "user" ? { ...prev, currentWorkspaceId: id, notice: null } : prev,
    );
  }, []);

  const refreshWorkspaces = useCallback(async (selectId?: string, notice: string | null = null) => {
    // Switch to `selectId`; with a notice (they just left), forget the old choice.
    if (selectId) setSavedWorkspaceId(selectId);
    else if (notice !== null) setSavedWorkspaceId(null);
    const next = await loadUser();
    setSession(next.status === "user" && notice !== null ? { ...next, notice } : next);
  }, []);

  const value = useMemo(
    () => ({
      session,
      login,
      register,
      logout,
      continueAsGuest,
      createTeam,
      switchWorkspace,
      refreshWorkspaces,
    }),
    [
      session,
      login,
      register,
      logout,
      continueAsGuest,
      createTeam,
      switchWorkspace,
      refreshWorkspaces,
    ],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession() {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession must be used inside <SessionProvider>");
  return ctx;
}
