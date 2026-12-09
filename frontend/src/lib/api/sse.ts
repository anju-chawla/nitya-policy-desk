// Server-sent events over POST. EventSource can't POST or send headers, so this reads the
// response body with fetch + ReadableStream and parses "event:/data:" blocks itself.

import { API_BASE_URL, ApiError, toApiError } from "@/lib/api/client";
import { identityHeaders } from "@/lib/api/storage";
import type { AskDone, AskError, AskMeta, SourceItem } from "@/types/api";

export type AskHandlers = {
  onMeta?: (meta: AskMeta) => void;
  onSources?: (sources: SourceItem[]) => void;
  onToken?: (text: string) => void;
  onDone?: (done: AskDone) => void;
  onError?: (error: AskError) => void;
};

export type AskBody = {
  question: string;
  conversation_id?: string | null;
  document_ids?: string[] | null;
};

/** Parse complete SSE blocks out of `buffer`; returns what's left over (an incomplete block). */
export function parseSseBlocks(
  buffer: string,
  emit: (event: string, data: string) => void,
): string {
  const blocks = buffer.split(/\r?\n\r?\n/);
  const rest = blocks.pop() ?? "";
  for (const block of blocks) {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split(/\r?\n/)) {
      if (line.startsWith(":")) continue; // comment, e.g. ": ping"
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    }
    if (data.length > 0) emit(event, data.join("\n"));
  }
  return rest;
}

/** POST a question and stream the answer. Errors before the stream starts throw ApiError. */
export async function streamAsk(
  workspaceId: string,
  body: AskBody,
  handlers: AskHandlers,
  signal?: AbortSignal,
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(
      `${API_BASE_URL}/workspaces/${workspaceId}/chat/ask`,
      {
        method: "POST",
        headers: {
          Accept: "text/event-stream",
          "Content-Type": "application/json",
          ...identityHeaders(),
        },
        body: JSON.stringify(body),
        cache: "no-store",
        signal,
      },
    );
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(
      0,
      "network_error",
      "Can't reach the API. Check your connection.",
    );
  }
  if (!response.ok || !response.body) {
    const errorBody: unknown = await response.json().catch(() => null);
    throw toApiError(response.status, errorBody);
  }

  const emit = (event: string, raw: string) => {
    const data: unknown = JSON.parse(raw);
    if (event === "meta") handlers.onMeta?.(data as AskMeta);
    else if (event === "sources")
      handlers.onSources?.((data as { sources: SourceItem[] }).sources);
    else if (event === "token")
      handlers.onToken?.((data as { text: string }).text);
    else if (event === "done") handlers.onDone?.(data as AskDone);
    else if (event === "error") handlers.onError?.(data as AskError);
  };

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer = parseSseBlocks(
      buffer + decoder.decode(value, { stream: true }),
      emit,
    );
  }
  parseSseBlocks(buffer + decoder.decode() + "\n\n", emit);
}
