"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { AnswerText } from "@/components/chat/AnswerText";
import { ApiError } from "@/lib/api/client";
import * as api from "@/lib/api/endpoints";
import { streamAsk } from "@/lib/api/sse";
import type { ChatMessage, ConversationSummary } from "@/types/api";

type Props = {
  workspaceId: string;
  isGuest: boolean;
  questionLimit: number | null;
  /** Called after a question, so a guest's usage meter can update. */
  onUsageChange?: () => void;
};

const EXAMPLES = [
  "How many days of annual leave do I get?",
  "What is the hotel limit in metro cities?",
  "What do I need to do to work from another city for a week?",
];

/** Copies the answer as plain text (Markdown markers and citation brackets kept). */
function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      data-testid="copy-answer"
      onClick={() => {
        void navigator.clipboard.writeText(text).then(() => {
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1500);
        });
      }}
      className="mt-1 text-xs text-zinc-500 underline hover:text-zinc-700"
    >
      {copied ? "Copied" : "Copy answer"}
    </button>
  );
}

type Turn = ChatMessage & { pending?: boolean; error?: string };

function errorMessage(err: unknown): string {
  return err instanceof ApiError
    ? err.message
    : "Something went wrong. Please try again.";
}

export function ChatPanel({ workspaceId, isGuest, questionLimit, onUsageChange }: Props) {
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{
    text: string;
    rateLimited: boolean;
  } | null>(null);
  const [remaining, setRemaining] = useState<number | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  const loadList = useCallback(async () => {
    try {
      setConversations((await api.listConversations(workspaceId)).items);
    } catch {
      // the list is a convenience; asking still works
    }
  }, [workspaceId]);

  useEffect(() => {
    let cancelled = false;
    api
      .listConversations(workspaceId)
      .then((r) => {
        if (!cancelled) setConversations(r.items);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [workspaceId]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [turns]);

  async function open(id: string) {
    setNotice(null);
    try {
      const detail = await api.getConversation(workspaceId, id);
      setActiveId(id);
      setTurns(detail.messages);
    } catch (err) {
      setNotice({ text: errorMessage(err), rateLimited: false });
    }
  }

  function newChat() {
    setActiveId(null);
    setTurns([]);
    setNotice(null);
  }

  async function remove(id: string) {
    try {
      await api.deleteConversation(workspaceId, id);
      if (id === activeId) newChat();
      await loadList();
      onUsageChange?.();
    } catch (err) {
      setNotice({ text: errorMessage(err), rateLimited: false });
    }
  }

  function patchLast(patch: Partial<Turn> | ((t: Turn) => Partial<Turn>)) {
    setTurns((prev) => {
      const next = [...prev];
      const last = next[next.length - 1];
      next[next.length - 1] = {
        ...last,
        ...(typeof patch === "function" ? patch(last) : patch),
      };
      return next;
    });
  }

  async function onAsk(e: React.FormEvent) {
    e.preventDefault();
    const q = question.trim();
    if (!q || busy) return;
    setBusy(true);
    setNotice(null);
    setQuestion("");
    const now = new Date().toISOString();
    setTurns((prev) => [
      ...prev,
      {
        id: `q-${now}`,
        role: "user",
        content: q,
        citations: [],
        status: "complete",
        created_at: now,
      },
      {
        id: `a-${now}`,
        role: "assistant",
        content: "",
        citations: [],
        status: "complete",
        created_at: now,
        pending: true,
      },
    ]);
    try {
      await streamAsk(
        workspaceId,
        { question: q, conversation_id: activeId },
        {
          onMeta: (meta) => {
            setActiveId(meta.conversation_id);
            patchLast({ id: meta.message_id });
          },
          onToken: (text) => patchLast((t) => ({ content: t.content + text })),
          onDone: (done) => {
            patchLast({ citations: done.citations, pending: false });
            if (done.questions_remaining !== null)
              setRemaining(done.questions_remaining);
          },
          onError: (err) =>
            patchLast((t) => ({
              pending: false,
              status: t.content ? "partial" : "error",
              error: err.message,
            })),
        },
      );
      await loadList();
      onUsageChange?.();
    } catch (err) {
      const rateLimited = err instanceof ApiError && err.status === 429;
      setTurns((prev) => prev.slice(0, -2));
      setQuestion(q);
      setNotice({ text: errorMessage(err), rateLimited });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="chat-heading" className="flex flex-col gap-3">
      <div className="flex items-baseline justify-between">
        <h2 id="chat-heading" className="text-lg font-semibold">
          Ask your documents
        </h2>
        {isGuest && questionLimit !== null && remaining !== null && (
          <span data-testid="questions-left" className="text-sm text-zinc-500">
            {remaining} of {questionLimit} questions left
          </span>
        )}
      </div>
      <div className="grid gap-4 md:grid-cols-[14rem_1fr]">
        <aside className="flex flex-col gap-2" aria-label="Your conversations">
          <button
            type="button"
            onClick={newChat}
            className="rounded-md border border-zinc-300 bg-white px-3 py-2 text-sm font-medium"
          >
            New chat
          </button>
          <ul data-testid="conversation-list" className="flex flex-col gap-1">
            {conversations.map((c) => (
              <li key={c.id} className="group flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => void open(c.id)}
                  className={`min-w-0 flex-1 truncate rounded-md px-2 py-1.5 text-left text-sm ${
                    c.id === activeId
                      ? "bg-zinc-200 font-medium"
                      : "hover:bg-zinc-100"
                  }`}
                  title={c.title}
                >
                  {c.title}
                </button>
                <button
                  type="button"
                  aria-label={`Delete conversation ${c.title}`}
                  onClick={() => void remove(c.id)}
                  className="px-1 text-xs text-zinc-400 opacity-0 group-hover:opacity-100 focus:opacity-100"
                >
                  ✕
                </button>
              </li>
            ))}
          </ul>
          <p className="text-xs text-zinc-500">Only you can see your chats.</p>
        </aside>

        <div className="flex min-h-[20rem] flex-col rounded-lg border border-zinc-200 bg-white">
          <div
            data-testid="chat-messages"
            className="flex flex-1 flex-col gap-4 overflow-y-auto p-4"
          >
            {turns.length === 0 && (
              <div className="flex flex-col gap-3 text-sm text-zinc-500">
                <p>
                  Ask a question about the documents in this workspace. Answers
                  cite the page or section they come from.
                </p>
                <div className="flex flex-col gap-2" data-testid="example-questions">
                  <p>Try one (works with the sample policy pack):</p>
                  <div className="flex flex-wrap gap-2">
                    {EXAMPLES.map((ex) => (
                      <button
                        key={ex}
                        type="button"
                        onClick={() => setQuestion(ex)}
                        className="rounded-full border border-zinc-300 bg-white px-3 py-1 text-left text-zinc-700 hover:bg-zinc-100"
                      >
                        {ex}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            )}
            {turns.map((t) =>
              t.role === "user" ? (
                <div
                  key={t.id}
                  data-testid="user-message"
                  className="self-end rounded-lg bg-zinc-900 px-3 py-2 whitespace-pre-wrap text-white"
                >
                  {t.content}
                </div>
              ) : (
                <div
                  key={t.id}
                  data-testid="assistant-message"
                  className="max-w-full"
                >
                  {t.pending && !t.content ? (
                    <p className="text-sm text-zinc-500">
                      Searching your documents…
                    </p>
                  ) : (
                    <AnswerText
                      content={t.content}
                      citations={t.citations}
                      workspaceId={workspaceId}
                    />
                  )}
                  {(t.error || t.status !== "complete") && (
                    <p role="alert" className="mt-1 text-sm text-red-700">
                      {t.error ??
                        (t.status === "partial"
                          ? "The answer was cut off. Please ask again."
                          : "The answer failed. Please ask again.")}
                    </p>
                  )}
                  {!t.pending && t.content && <CopyButton text={t.content} />}
                </div>
              ),
            )}
            <div ref={bottom} />
          </div>
          {notice && (
            <p
              role="alert"
              data-testid={notice.rateLimited ? "rate-limit-banner" : "chat-notice"}
              className={
                notice.rateLimited
                  ? "mx-3 mb-2 rounded-md border border-orange-200 bg-orange-50 px-3 py-2 text-sm text-orange-800"
                  : "px-4 pb-2 text-sm text-red-700"
              }
            >
              {notice.text}
            </p>
          )}
          <form
            onSubmit={(e) => void onAsk(e)}
            className="flex gap-2 border-t border-zinc-200 p-3"
          >
            <label htmlFor="question" className="sr-only">
              Your question
            </label>
            <textarea
              id="question"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  e.currentTarget.form?.requestSubmit();
                }
              }}
              maxLength={2000}
              rows={2}
              placeholder="e.g. How many days of paid leave do I get?"
              className="flex-1 resize-none rounded-md border border-zinc-300 px-3 py-2 text-sm"
            />
            <button
              type="submit"
              disabled={busy || !question.trim()}
              className="self-end rounded-md bg-zinc-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
            >
              {busy ? "Answering…" : "Ask"}
            </button>
          </form>
        </div>
      </div>
    </section>
  );
}
