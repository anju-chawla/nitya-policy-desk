"use client";

import { useEffect, useState } from "react";

import { ApiError, API_BASE_URL, apiFetch } from "@/lib/api/client";
import type { Health } from "@/types/api";

type State =
  | { kind: "loading" }
  | { kind: "healthy"; health: Health }
  | { kind: "degraded"; health: Health }
  | { kind: "error"; message: string };

export function HealthStatus() {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    let cancelled = false;
    // /health answers 503 with a JSON body when the DB or pgvector is missing.
    apiFetch<Health>("/health", { acceptStatuses: [503] })
      .then((health) => {
        if (cancelled) return;
        setState({ kind: health.status === "ok" ? "healthy" : "degraded", health });
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setState({
          kind: "error",
          message: err instanceof ApiError ? err.message : "Unexpected error",
        });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (state.kind === "loading") {
    return (
      <p data-testid="health-status" className="text-zinc-500">
        Checking API…
      </p>
    );
  }
  if (state.kind === "healthy") {
    return (
      <p data-testid="health-status" className="font-medium text-emerald-700">
        API healthy · pgvector {state.health.pgvector}
      </p>
    );
  }
  if (state.kind === "degraded") {
    return (
      <p data-testid="health-status" className="font-medium text-amber-700">
        API degraded · database {state.health.db} · pgvector {state.health.pgvector ?? "missing"}
      </p>
    );
  }
  return (
    <p data-testid="health-status" className="font-medium text-red-700">
      API unreachable: {state.message}{" "}
      <span className="block text-sm font-normal text-zinc-500">({API_BASE_URL})</span>
    </p>
  );
}
