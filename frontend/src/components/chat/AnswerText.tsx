"use client";

import { type ReactNode, useState } from "react";

import * as api from "@/lib/api/endpoints";
import type { Citation } from "@/types/api";

// Model output is only ever turned into React elements here, never into HTML. Supported
// Markdown: paragraphs, numbered lists ("1. "), bulleted lists ("- ", "* ", "• ") and **bold**.

// [file, p.4] / [file, p.4-5] / [file, §3]; gpt-oss sometimes uses 【…】 brackets.
const CITATION =
  /[[【]([^[\]【】\n]+?),\s*(?:p\.?\s*(\d+)(?:\s*[-‐-―]\s*\d+)?|§\s*(\d+))\s*[\]】]/g;
const BOLD = /\*\*([^*\n]+?)\*\*/g;
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;
const BULLET = /^\s*[-*•]\s+(.*)$/;

// Same normalisation as the backend: look-alike hyphens and no-break spaces.
function norm(name: string): string {
  return name
    .replace(/[‐-―−]/g, "-")
    .replace(/[   ]/g, " ")
    .trim()
    .replace(/^[*`'"]+|[*`'"]+$/g, "")
    .toLowerCase()
    .split(/\s+/)
    .join(" ");
}

function findCitation(
  citations: Citation[],
  name: string,
  page: number | null,
  section: number | null,
) {
  return citations.find(
    (c) =>
      norm(c.filename) === norm(name) &&
      (page !== null ? c.page === page : c.section === section),
  );
}

function titleOf(c: Citation): string {
  return c.title ?? c.filename.replace(/\.[^.]+$/, "").replace(/_/g, " ");
}

/** Chip text: policy title and page (or §N). */
export function citationLabel(c: Citation): string {
  if (c.page !== null) return `${titleOf(c)}, p.${c.page}`;
  if (c.section !== null) return `${titleOf(c)}, §${c.section}`;
  return titleOf(c);
}

export function withBold(text: string, keyPrefix = ""): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(BOLD)) {
    const index = match.index ?? 0;
    if (index > last) out.push(text.slice(last, index));
    out.push(<strong key={`${keyPrefix}b${index}`}>{match[1]}</strong>);
    last = index + match[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

type Block =
  | { kind: "p"; lines: string[] }
  | { kind: "ol"; items: string[]; start: number }
  | { kind: "ul"; items: string[] };

const NUMBER = /^\s*(\d+)[.)]/;

/** Split the answer into paragraphs and lists. Works on partial text while it streams. */
export function toBlocks(content: string): Block[] {
  const blocks: Block[] = [];
  let gap = false; // a blank line since the last text line
  for (const raw of content.split("\n")) {
    const line = raw.trimEnd();
    const last = blocks[blocks.length - 1];
    if (!line.trim()) {
      gap = true;
      continue;
    }
    const numbered = NUMBERED.exec(line);
    const bullet = numbered ? null : BULLET.exec(line);
    if (numbered) {
      // Models often put blank lines between steps: keep them in one list.
      if (last?.kind === "ol") last.items.push(numbered[1]);
      else
        blocks.push({
          kind: "ol",
          items: [numbered[1]],
          start: Number(NUMBER.exec(line)?.[1] ?? 1),
        });
    } else if (bullet) {
      if (last?.kind === "ul") last.items.push(bullet[1]);
      else blocks.push({ kind: "ul", items: [bullet[1]] });
    } else if (last && last.kind !== "p" && !gap && /^\s{2,}/.test(raw)) {
      last.items[last.items.length - 1] += ` ${line.trim()}`; // indented continuation
    } else if (last?.kind === "p" && !gap) {
      last.lines.push(line.trim());
    } else {
      blocks.push({ kind: "p", lines: [line.trim()] });
    }
    gap = false;
  }
  return blocks;
}

export function AnswerText({
  content,
  citations,
  workspaceId,
}: {
  content: string;
  citations: Citation[];
  workspaceId: string;
}) {
  const [open, setOpen] = useState<number | null>(null);
  const [opening, setOpening] = useState(false);
  const [openError, setOpenError] = useState<string | null>(null);
  const shown =
    open === null ? null : citations.find((c) => c.chunk_id === open);

  // Text with verified citations as chips and **bold** as <strong>. Unverified citations stay
  // as plain text.
  function inline(text: string, key: string): ReactNode[] {
    const out: ReactNode[] = [];
    let last = 0;
    for (const match of text.matchAll(CITATION)) {
      const index = match.index ?? 0;
      const page = match[2] ? Number(match[2]) : null;
      const section = match[3] ? Number(match[3]) : null;
      const citation = findCitation(citations, match[1], page, section);
      if (!citation) continue;
      if (index > last)
        out.push(...withBold(text.slice(last, index), `${key}-${last}`));
      out.push(
        <button
          key={`${key}-c${index}`}
          type="button"
          data-testid="citation-chip"
          onClick={() => {
            setOpenError(null);
            setOpen(open === citation.chunk_id ? null : citation.chunk_id);
          }}
          className="mx-0.5 inline-flex items-center rounded-full bg-sky-100 px-2 py-0.5 align-baseline text-xs font-medium text-sky-900 hover:bg-sky-200"
          aria-expanded={open === citation.chunk_id}
        >
          {citationLabel(citation)}
        </button>,
      );
      last = index + match[0].length;
    }
    if (last < text.length)
      out.push(...withBold(text.slice(last), `${key}-${last}`));
    return out;
  }

  // Open the stored PDF at the cited page in a new tab. The tab is opened during the click
  // (so pop-up blockers allow it) and pointed at the file once it has downloaded.
  async function openPage(c: Citation) {
    setOpenError(null);
    const tab = window.open("", "_blank");
    setOpening(true);
    try {
      const blob = await api.getDocumentFile(workspaceId, c.document_id);
      const url = URL.createObjectURL(blob);
      const target = c.page !== null ? `${url}#page=${c.page}` : url;
      if (tab) tab.location.href = target;
      else window.location.assign(target);
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch {
      tab?.close();
      setOpenError("The document couldn't be opened. Please try again.");
    } finally {
      setOpening(false);
    }
  }

  const blocks = toBlocks(content);
  return (
    <div className="space-y-3 leading-relaxed" data-testid="answer-text">
      {blocks.map((b, i) =>
        b.kind === "p" ? (
          <p key={i}>
            {b.lines.flatMap((line, j) => [
              ...(j > 0 ? [<br key={`${i}-br${j}`} />] : []),
              ...inline(line, `${i}-${j}`),
            ])}
          </p>
        ) : b.kind === "ol" ? (
          <ol key={i} start={b.start} className="list-decimal space-y-1.5 pl-6">
            {b.items.map((item, j) => (
              <li key={j}>{inline(item, `${i}-${j}`)}</li>
            ))}
          </ol>
        ) : (
          <ul key={i} className="list-disc space-y-1.5 pl-6">
            {b.items.map((item, j) => (
              <li key={j}>{inline(item, `${i}-${j}`)}</li>
            ))}
          </ul>
        ),
      )}
      {shown && (
        <blockquote
          data-testid="citation-snippet"
          className="mt-4 rounded-md border-l-4 border-sky-300 bg-sky-50 px-3 py-2 text-sm text-zinc-700"
        >
          <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2">
            <span className="text-xs font-semibold text-sky-900">
              {citationLabel(shown)}
              {shown.section_title ? ` · ${shown.section_title}` : ""}
            </span>
            {shown.page !== null && (
              <button
                type="button"
                data-testid="open-cited-page"
                onClick={() => void openPage(shown)}
                disabled={opening}
                className="text-xs font-medium text-sky-800 underline hover:text-sky-950 disabled:opacity-60"
              >
                {opening ? "Opening…" : `Open page ${shown.page}`}
              </button>
            )}
          </div>
          <span className="whitespace-pre-wrap">
            {shown.snippet}
            {shown.snippet.length >= 600 ? "…" : ""}
          </span>
          {openError && (
            <p role="alert" className="mt-1 text-xs text-red-700">
              {openError}
            </p>
          )}
        </blockquote>
      )}
    </div>
  );
}
