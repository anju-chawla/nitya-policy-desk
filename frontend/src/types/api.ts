// TypeScript mirrors of backend response schemas (backend/app/schemas, app/api/routes).

export type Health = {
  status: "ok" | "degraded";
  db: "ok" | "error";
  pgvector: string | null;
  storage_backend: string;
};

export type ApiErrorBody = {
  error: { code: string; message: string; retry_after: number | null };
};
