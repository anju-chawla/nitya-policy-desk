"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  formatSize,
  MAX_UPLOAD_MB,
  precheck,
} from "@/components/documents/format";
import { StatusBadge } from "@/components/documents/StatusBadge";
import { ApiError } from "@/lib/api/client";
import * as api from "@/lib/api/endpoints";
import type { DocumentItem, DocumentList } from "@/types/api";

// Three short, made-up policies (backend/scripts/make_sample_pack.py), served by the site.
const SAMPLE_PACK = [
  "Larkspur_Leave_Policy.pdf",
  "Larkspur_Travel_and_Expenses_Policy.pdf",
  "Larkspur_Hybrid_Work_Policy.pdf",
];

// While any document is queued or processing, the list is refreshed this often.
const POLL_MS = Number(process.env.NEXT_PUBLIC_DOCUMENT_POLL_MS ?? 2000);

// Failures that can succeed on a second try (quota, outages, restarts). A scanned or broken
// file fails the same way every time, so it gets no Retry button.
const RETRYABLE = new Set([
  "embedding_quota",
  "embedding_unavailable",
  "storage_unavailable",
  "interrupted",
  "internal_error",
]);

type Upload = {
  key: string;
  name: string;
  progress: number;
  state: "uploading" | "failed" | "rate-limited";
  error?: string;
};

type Props = {
  workspaceId: string;
  canUpload: boolean;
  isGuest: boolean;
  /** Called after an upload, so a guest's usage meter can update. */
  onUsageChange?: () => void;
};

function errorMessage(err: unknown): string {
  return err instanceof ApiError
    ? err.message
    : "Something went wrong. Please try again.";
}

export function DocumentsPanel({ workspaceId, canUpload, isGuest, onUsageChange }: Props) {
  const [list, setList] = useState<DocumentList | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [retryingId, setRetryingId] = useState<string | null>(null);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const refresh = useCallback(async () => {
    try {
      setList(await api.listDocuments(workspaceId));
      setLoadError(null);
    } catch (err) {
      setLoadError(errorMessage(err));
    }
  }, [workspaceId]);

  useEffect(() => {
    let cancelled = false;
    api
      .listDocuments(workspaceId)
      .then((result) => {
        if (!cancelled) setList(result);
      })
      .catch((err: unknown) => {
        if (!cancelled) setLoadError(errorMessage(err));
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId]);

  const inFlight = list?.items.some(
    (d) => d.status === "pending" || d.status === "processing",
  );
  useEffect(() => {
    if (!inFlight) return;
    const timer = window.setInterval(() => void refresh(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [inFlight, refresh]);

  function patchUpload(key: string, patch: Partial<Upload>) {
    setUploads((prev) =>
      prev.map((u) => (u.key === key ? { ...u, ...patch } : u)),
    );
  }

  async function uploadOne(file: File) {
    const key = `${file.name}-${file.size}-${Math.random().toString(36).slice(2)}`;
    const problem = precheck(file);
    setUploads((prev) => [
      ...prev,
      problem
        ? { key, name: file.name, progress: 0, state: "failed", error: problem }
        : { key, name: file.name, progress: 0, state: "uploading" },
    ]);
    if (problem) return;
    try {
      const doc = await api.uploadDocument(workspaceId, file, (p) =>
        patchUpload(key, { progress: p }),
      );
      setUploads((prev) => prev.filter((u) => u.key !== key));
      onUsageChange?.();
      if (doc.duplicate_of) {
        setNotice(
          `"${doc.filename}" looks identical to a file that's already here.`,
        );
      }
      await refresh();
    } catch (err) {
      const rateLimited = err instanceof ApiError && err.status === 429;
      patchUpload(key, {
        state: rateLimited ? "rate-limited" : "failed",
        error: errorMessage(err),
      });
    }
  }

  const [loadingPack, setLoadingPack] = useState(false);

  async function loadSamplePack() {
    setNotice(null);
    setLoadingPack(true);
    try {
      const files = await Promise.all(
        SAMPLE_PACK.map(async (name) => {
          const resp = await fetch(`/sample-pack/${name}`);
          if (!resp.ok) throw new Error(name);
          return new File([await resp.blob()], name, { type: "application/pdf" });
        }),
      );
      // One after another: the API processes one document at a time anyway.
      for (const file of files) await uploadOne(file);
    } catch {
      setNotice("The sample policies couldn't be loaded. Please try again.");
    } finally {
      setLoadingPack(false);
    }
  }

  function onFiles(files: FileList | null) {
    if (!files) return;
    setNotice(null);
    for (const file of Array.from(files)) void uploadOne(file);
  }

  async function onDelete(doc: DocumentItem) {
    setDeletingId(doc.id);
    try {
      await api.deleteDocument(workspaceId, doc.id);
      setConfirmId(null);
      await refresh();
    } catch (err) {
      setNotice(errorMessage(err));
    } finally {
      setDeletingId(null);
    }
  }

  // Fetch the stored file (the API needs our auth header, so a plain link won't do) and save it.
  async function onDownload(doc: DocumentItem) {
    setDownloadingId(doc.id);
    try {
      const blob = await api.getDocumentFile(workspaceId, doc.id);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = doc.filename;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      setNotice(errorMessage(err));
    } finally {
      setDownloadingId(null);
    }
  }

  async function onRetry(doc: DocumentItem) {
    setRetryingId(doc.id);
    try {
      await api.retryDocument(workspaceId, doc.id);
      await refresh();
    } catch (err) {
      setNotice(errorMessage(err));
    } finally {
      setRetryingId(null);
    }
  }

  function uploaderLabel(doc: DocumentItem): string {
    if (doc.uploaded_by) return doc.uploaded_by.display_name ?? "A member";
    return isGuest ? "You (guest)" : "A former member";
  }

  return (
    <section
      className="flex flex-col gap-4"
      aria-labelledby="documents-heading"
    >
      <div className="flex items-baseline justify-between">
        <h2 id="documents-heading" className="text-lg font-semibold">
          Documents
        </h2>
        {list && (
          <span data-testid="files-usage" className="text-sm text-zinc-500">
            {list.usage.files_used} of {list.usage.files_limit} files
          </span>
        )}
      </div>

      {canUpload ? (
        <div
          data-testid="dropzone"
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            onFiles(e.dataTransfer.files);
          }}
          className={`rounded-lg border-2 border-dashed p-8 text-center transition-colors ${
            dragging
              ? "border-zinc-900 bg-zinc-100"
              : "border-zinc-300 bg-white"
          }`}
        >
          <p className="text-zinc-700">
            Drag and drop PDF, Word (.docx) or text files here
          </p>
          <p className="mt-1 text-sm text-zinc-500">
            Up to {MAX_UPLOAD_MB} MB each
          </p>
          <button
            type="button"
            onClick={() => input.current?.click()}
            className="mt-4 rounded-md bg-zinc-900 px-4 py-2 text-sm font-medium text-white"
          >
            Choose files
          </button>
          <input
            ref={input}
            type="file"
            multiple
            accept=".pdf,.docx,.txt,application/pdf,text/plain,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            className="hidden"
            data-testid="file-input"
            onChange={(e) => {
              onFiles(e.target.files);
              e.target.value = "";
            }}
          />
        </div>
      ) : (
        <p className="rounded-lg border border-zinc-200 bg-white p-4 text-sm text-zinc-600">
          Only owners and admins can upload or delete documents in this
          workspace.
        </p>
      )}

      {notice && (
        <p role="status" className="text-sm text-amber-700">
          {notice}
        </p>
      )}

      {uploads.length > 0 && (
        <ul className="flex flex-col gap-2">
          {uploads.map((u) => (
            <li
              key={u.key}
              data-testid="upload-row"
              className="flex items-center gap-3 rounded-md border border-zinc-200 bg-white px-4 py-3"
            >
              <span className="min-w-0 flex-1 truncate font-medium">
                {u.name}
              </span>
              {u.state === "uploading" ? (
                <div
                  className="h-2 w-32 overflow-hidden rounded-full bg-zinc-200"
                  role="progressbar"
                  aria-valuenow={Math.round(u.progress * 100)}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-label={`Uploading ${u.name}`}
                >
                  <div
                    className="h-full bg-zinc-900 transition-all"
                    style={{ width: `${Math.round(u.progress * 100)}%` }}
                  />
                </div>
              ) : (
                <span role="alert" className="text-sm text-red-700">
                  {u.error}
                </span>
              )}
              <StatusBadge state={u.state} />
              {u.state !== "uploading" && (
                <button
                  type="button"
                  onClick={() =>
                    setUploads((prev) => prev.filter((x) => x.key !== u.key))
                  }
                  className="text-sm text-zinc-500 underline"
                >
                  Dismiss
                </button>
              )}
            </li>
          ))}
        </ul>
      )}

      {loadError && (
        <p role="alert" className="text-sm text-red-700">
          {loadError}
        </p>
      )}

      {!list && !loadError && (
        <ul
          aria-label="Loading documents"
          data-testid="documents-skeleton"
          className="flex flex-col divide-y divide-zinc-200 rounded-lg border border-zinc-200 bg-white"
        >
          {[0, 1].map((i) => (
            <li key={i} className="flex animate-pulse flex-col gap-2 px-4 py-3">
              <span className="h-4 w-2/5 rounded bg-zinc-200" />
              <span className="h-3 w-3/5 rounded bg-zinc-100" />
            </li>
          ))}
        </ul>
      )}

      {list && list.items.length === 0 && uploads.length === 0 && (
        <div
          data-testid="documents-empty"
          className="flex flex-col items-start gap-2 rounded-lg border border-zinc-200 bg-white p-4 text-sm text-zinc-600"
        >
          <p>No documents yet.</p>
          {canUpload && (
            <>
              <p>
                No policies at hand? Load three short, made-up HR policies
                (leave, travel, hybrid work) and start asking.
              </p>
              <button
                type="button"
                data-testid="load-sample-pack"
                disabled={loadingPack}
                onClick={() => void loadSamplePack()}
                className="rounded-md border border-zinc-300 bg-white px-3 py-1.5 font-medium text-zinc-900 disabled:opacity-60"
              >
                {loadingPack ? "Loading…" : "Load sample policy pack"}
              </button>
            </>
          )}
        </div>
      )}

      {list && list.items.length > 0 && (
        <ul
          data-testid="document-list"
          className="flex flex-col divide-y divide-zinc-200 rounded-lg border border-zinc-200 bg-white"
        >
          {list.items.map((doc) => (
            <li
              key={doc.id}
              data-testid="document-row"
              className="flex flex-wrap items-center gap-3 px-4 py-3"
            >
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">{doc.filename}</p>
                <p className="text-xs text-zinc-500">
                  {formatSize(doc.size_bytes)}
                  {doc.page_count
                    ? ` · ${doc.page_count} page${doc.page_count === 1 ? "" : "s"}`
                    : ""}
                  {" · uploaded by "}
                  {uploaderLabel(doc)}
                  {" · "}
                  {new Date(doc.created_at).toLocaleString()}
                </p>
                {doc.status === "failed" && doc.error_message && (
                  <p
                    data-testid="document-error"
                    className="text-xs text-red-700"
                  >
                    {doc.error_message}
                  </p>
                )}
              </div>
              <StatusBadge state={doc.status} />
              <button
                type="button"
                aria-label={`Download ${doc.filename}`}
                data-testid="download-document"
                disabled={downloadingId === doc.id}
                onClick={() => void onDownload(doc)}
                className="text-sm text-zinc-600 underline disabled:opacity-60"
              >
                {downloadingId === doc.id ? "Downloading…" : "Download"}
              </button>
              {canUpload &&
                doc.status === "failed" &&
                RETRYABLE.has(doc.error_code ?? "") && (
                  <button
                    type="button"
                    aria-label={`Retry ${doc.filename}`}
                    disabled={retryingId === doc.id}
                    onClick={() => void onRetry(doc)}
                    className="rounded-md border border-zinc-300 px-2 py-1 text-sm font-medium disabled:opacity-60"
                  >
                    {retryingId === doc.id ? "Retrying…" : "Retry"}
                  </button>
                )}
              {canUpload &&
                (confirmId === doc.id ? (
                  <span className="flex items-center gap-2 text-sm">
                    <span>Delete this file?</span>
                    <button
                      type="button"
                      disabled={deletingId === doc.id}
                      onClick={() => void onDelete(doc)}
                      className="rounded-md bg-red-700 px-2 py-1 font-medium text-white disabled:opacity-60"
                    >
                      {deletingId === doc.id ? "Deleting…" : "Delete"}
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmId(null)}
                      className="text-zinc-600 underline"
                    >
                      Cancel
                    </button>
                  </span>
                ) : (
                  <button
                    type="button"
                    aria-label={`Delete ${doc.filename}`}
                    onClick={() => setConfirmId(doc.id)}
                    className="text-sm text-zinc-600 underline"
                  >
                    Delete
                  </button>
                ))}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
