"use client";

import { type ReactNode, useState } from "react";

import type { Citation } from "@/types/api";

// [file, p.4] / [file, p.4-5] / [file, §3]; gpt-oss sometimes uses \u3010…\u3011 brackets.
// Model output is only ever rendered as React text, never as HTML.
const CITATION =
  /[[\u3010]([^[\]\u3010\u3011\n]+?),\s*(?:p\.?\s*(\d+)(?:\s*[-\u2010-\u2015]\s*\d+)?|§\s*(\d+))\s*[\]\u3011]/g;

// Same normalisation as the backend: look-alike hyphens and no-break spaces.
function norm(name: string): string {
  return name
    .replace(/[\u2010-\u2015\u2212]/g, "-")
    .replace(/[\u00a0\u202f\u2007]/g, " ")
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

export function citationLabel(c: Citation): string {
  if (c.page !== null) return `${c.filename}, p.${c.page}`;
  if (c.section !== null) return `${c.filename}, §${c.section}`;
  return c.filename;
}

type Part =
  | { kind: "text"; text: string }
  | { kind: "cite"; text: string; citation: Citation };

function split(content: string, citations: Citation[]): Part[] {
  const parts: Part[] = [];
  let last = 0;
  for (const match of content.matchAll(CITATION)) {
    const index = match.index ?? 0;
    const page = match[2] ? Number(match[2]) : null;
    const section = match[3] ? Number(match[3]) : null;
    const citation = findCitation(citations, match[1], page, section);
    if (!citation) continue; // not verified against a retrieved chunk: stays plain text
    if (index > last)
      parts.push({ kind: "text", text: content.slice(last, index) });
    parts.push({ kind: "cite", text: match[0], citation });
    last = index + match[0].length;
  }
  if (last < content.length)
    parts.push({ kind: "text", text: content.slice(last) });
  return parts;
}

// The model writes markdown bold (**text**). Show it as <strong>, built as React elements,
// never as HTML. Anything else (an unclosed ** while streaming, single *) stays as typed.
const BOLD = /\*\*([^*\n]+?)\*\*/g;

export function withBold(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(BOLD)) {
    const index = match.index ?? 0;
    if (index > last) out.push(text.slice(last, index));
    out.push(<strong key={index}>{match[1]}</strong>);
    last = index + match[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function AnswerText({
  content,
  citations,
}: {
  content: string;
  citations: Citation[];
}) {
  const [open, setOpen] = useState<number | null>(null);
  const parts = split(content, citations);
  const shown =
    open === null ? null : citations.find((c) => c.chunk_id === open);
  return (
    <div>
      <p className="whitespace-pre-wrap leading-relaxed">
        {parts.map((part, i) =>
          part.kind === "text" ? (
            <span key={i}>{withBold(part.text)}</span>
          ) : (
            <button
              key={i}
              type="button"
              data-testid="citation-chip"
              onClick={() =>
                setOpen(
                  open === part.citation.chunk_id
                    ? null
                    : part.citation.chunk_id,
                )
              }
              className="mx-0.5 inline-flex items-center rounded-full bg-sky-100 px-2 py-0.5 align-baseline text-xs font-medium text-sky-900 hover:bg-sky-200"
              aria-expanded={open === part.citation.chunk_id}
            >
              {citationLabel(part.citation)}
            </button>
          ),
        )}
      </p>
      {shown && (
        <blockquote
          data-testid="citation-snippet"
          className="mt-2 rounded-md border-l-4 border-sky-300 bg-sky-50 px-3 py-2 text-sm whitespace-pre-wrap text-zinc-700"
        >
          <span className="mb-1 block text-xs font-semibold text-sky-900">
            {citationLabel(shown)}
          </span>
          {shown.snippet}
          {shown.snippet.length >= 600 ? "…" : ""}
        </blockquote>
      )}
    </div>
  );
}
