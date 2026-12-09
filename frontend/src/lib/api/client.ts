// The only way the frontend talks to the backend. Identity headers (JWT or
// X-Guest-Session-Id) are added here, in one place.

import { identityHeaders } from "@/lib/api/storage";
import type { ApiErrorBody } from "@/types/api";

export const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1"
).replace(/\/$/, "");

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly retryAfter: number | null = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function isApiErrorBody(value: unknown): value is ApiErrorBody {
  return (
    typeof value === "object" &&
    value !== null &&
    "error" in value &&
    typeof (value as ApiErrorBody).error?.code === "string"
  );
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit & { acceptStatuses?: number[] } = {},
): Promise<T> {
  const { acceptStatuses = [], ...requestInit } = init;
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...requestInit,
      headers: { Accept: "application/json", ...identityHeaders(), ...requestInit.headers },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "network_error", "Can't reach the API. Is the backend running?");
  }

  const body: unknown = response.status === 204 ? null : await response.json().catch(() => null);
  if (response.ok || acceptStatuses.includes(response.status)) {
    return body as T;
  }
  if (isApiErrorBody(body)) {
    throw new ApiError(
      response.status,
      body.error.code,
      body.error.message,
      body.error.retry_after,
    );
  }
  throw new ApiError(response.status, "http_error", `Request failed (${response.status})`);
}

/** A file from the API (e.g. a stored PDF), with the same identity headers as apiFetch. */
export async function apiFetchBlob(path: string): Promise<Blob> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      headers: { ...identityHeaders() },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "network_error", "Can't reach the API. Is the backend running?");
  }
  if (!response.ok) {
    throw toApiError(response.status, await response.json().catch(() => null));
  }
  return response.blob();
}

export function toApiError(status: number, body: unknown): ApiError {
  if (isApiErrorBody(body)) {
    return new ApiError(status, body.error.code, body.error.message, body.error.retry_after);
  }
  return new ApiError(status, "http_error", `Request failed (${status})`);
}

/**
 * Upload one file as multipart/form-data with progress (fetch can't report upload progress).
 * Goes straight from the browser to the API: Vercel functions cap bodies at 4.5 MB.
 */
export function apiUpload<T>(
  path: string,
  file: File,
  onProgress?: (fraction: number) => void,
): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE_URL}${path}`);
    xhr.setRequestHeader("Accept", "application/json");
    for (const [name, value] of Object.entries(identityHeaders())) {
      xhr.setRequestHeader(name, value);
    }
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) onProgress(event.loaded / event.total);
    };
    xhr.onerror = () =>
      reject(new ApiError(0, "network_error", "Can't reach the API. Check your connection."));
    xhr.onload = () => {
      let body: unknown = null;
      try {
        body = xhr.responseText ? JSON.parse(xhr.responseText) : null;
      } catch {
        body = null;
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as T);
      else reject(toApiError(xhr.status, body));
    };
    const form = new FormData();
    form.append("file", file);
    xhr.send(form);
  });
}
