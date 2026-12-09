// Browser storage for identity. The JWT lives in localStorage (survives tabs and
// restarts); the guest id lives in sessionStorage (one guest per tab, gone on close).

// Keys keep the old "aad." prefix on purpose: renaming them would sign everyone out.
const TOKEN_KEY = "aad.token";
const GUEST_KEY = "aad.guestSessionId";
const WORKSPACE_KEY = "aad.workspaceId";

function store(kind: "local" | "session"): Storage | null {
  if (typeof window === "undefined") return null;
  return kind === "local" ? window.localStorage : window.sessionStorage;
}

function read(kind: "local" | "session", key: string): string | null {
  return store(kind)?.getItem(key) ?? null;
}

function write(kind: "local" | "session", key: string, value: string | null): void {
  const s = store(kind);
  if (!s) return;
  if (value === null) s.removeItem(key);
  else s.setItem(key, value);
}

export const getToken = () => read("local", TOKEN_KEY);
export const setToken = (value: string | null) => write("local", TOKEN_KEY, value);
export const getGuestId = () => read("session", GUEST_KEY);
export const setGuestId = (value: string | null) => write("session", GUEST_KEY, value);
export const getSavedWorkspaceId = () => read("local", WORKSPACE_KEY);
export const setSavedWorkspaceId = (value: string | null) => write("local", WORKSPACE_KEY, value);

/** Headers that identify the caller. A JWT wins over a guest id (the backend agrees). */
export function identityHeaders(): Record<string, string> {
  const token = getToken();
  if (token) return { Authorization: `Bearer ${token}` };
  const guestId = getGuestId();
  if (guestId) return { "X-Guest-Session-Id": guestId };
  return {};
}
