// TypeScript mirrors of backend response schemas (backend/app/schemas, app/api/routes).

export type Health = {
  status: "ok" | "degraded";
  db: "ok" | "error";
  pgvector: string | null;
  storage_backend: string;
  storage_configured: string[];
};

export type ApiErrorBody = {
  error: { code: string; message: string; retry_after: number | null };
};

export type User = {
  id: string;
  email: string;
  display_name: string | null;
  personal_workspace_id: string | null;
  created_at: string;
};

export type TokenResponse = { access_token: string; token_type: "bearer" };

export type WorkspaceKind = "personal" | "team" | "guest";
export type Role = "owner" | "admin" | "member";

export type WorkspaceSummary = {
  id: string;
  name: string;
  kind: WorkspaceKind;
  role: Role;
  member_count: number;
};

export type WorkspaceDetail = {
  id: string;
  name: string;
  kind: WorkspaceKind;
  role: Role;
  created_at: string;
  usage: { members: number; members_limit: number };
};

export type GuestLimits = { files: number; questions: number };

export type GuestSessionCreated = {
  guest_session_id: string;
  workspace_id: string;
  limits: GuestLimits;
  ttl_minutes: number;
};

export type GuestSessionInfo = {
  guest_session_id: string;
  workspace_id: string;
  files_used: number;
  questions_used: number;
  limits: GuestLimits;
  last_seen_at: string;
};

export type GuestClaimResult = {
  workspace_id: string;
  documents_moved: number;
  conversations_moved: number;
};

export type DocumentStatus = "pending" | "processing" | "ready" | "failed";

export type DocumentItem = {
  id: string;
  filename: string;
  mime_type: string;
  size_bytes: number;
  page_count: number | null;
  status: DocumentStatus;
  error_code: string | null;
  error_message: string | null;
  chunk_count: number;
  uploaded_by: { id: string; display_name: string | null } | null;
  created_at: string;
  processed_at: string | null;
  duplicate_of: string | null;
};

export type DocumentList = {
  items: DocumentItem[];
  usage: { files_used: number; files_limit: number };
};

export type Citation = {
  document_id: string;
  chunk_id: number;
  filename: string;
  page: number | null;
  section: number | null;
  snippet: string;
  title?: string; // readable policy title (older saved answers don't have it)
  section_title?: string | null; // DOCX heading, when the section has one
};

export type SourceItem = Citation & { distance: number };

export type MessageStatus = "complete" | "partial" | "error";

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  status: MessageStatus;
  created_at: string;
};

export type ConversationSummary = { id: string; title: string; updated_at: string };

export type ConversationList = { items: ConversationSummary[]; next_cursor: string | null };

export type ConversationDetail = ConversationSummary & { messages: ChatMessage[] };

// Server-sent events from POST /workspaces/{ws}/chat/ask, in order: meta, sources, token…, done | error.
export type AskMeta = {
  conversation_id: string;
  message_id: string;
  provider: string | null;
  model: string | null;
};
export type AskDone = {
  citations: Citation[];
  usage: { prompt_tokens: number | null; completion_tokens: number | null };
  provider: string | null;
  model: string | null;
  questions_remaining: number | null;
};
export type AskError = {
  code: string;
  message: string;
  retry_after?: number | null;
  attempts?: string[];
};

export type InviteRole = "admin" | "member";
export type InviteStatus = "pending" | "accepted" | "revoked" | "expired";

export type Member = {
  user_id: string;
  email: string;
  display_name: string | null;
  role: Role;
  joined_at: string;
};

export type InviteCreated = {
  id: string;
  invite_url: string;
  role: InviteRole;
  email: string | null;
  expires_at: string;
};

export type Invite = {
  id: string;
  role: InviteRole;
  email: string | null;
  created_by: string | null;
  created_at: string;
  expires_at: string;
  status: InviteStatus;
};

export type InvitePreview = {
  workspace_name: string;
  role: InviteRole;
  inviter_name: string | null;
  expires_at: string;
  email_locked: boolean;
};

export type InviteAccepted = { workspace_id: string; role: InviteRole };
