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

  const body: unknown =
    response.status === 204 ? null : await response.json().catch(() => null);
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
