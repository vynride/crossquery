import type {
  CatalogResponse,
  DataSourceInfo,
  EvalReport,
  EvaluationRun,
  RunRecord,
} from "./types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData
        ? {}
        : { "Content-Type": "application/json" }),
      ...(init?.headers ?? {}),
    },
    cache: "no-store",
  });
  if (!response.ok) {
    const body = await response.text();
    let detail = body;
    try {
      const parsed = JSON.parse(body);
      detail = typeof parsed.detail === "string" ? parsed.detail : body;
    } catch {
      // Some upstream failures return plain text rather than a JSON error body.
    }
    throw new Error(detail || `Request failed: ${response.status}`);
  }
  return (await response.json()) as T;
}

export const api = {
  connections: () => request<DataSourceInfo[]>("/connections"),
  addConnection: (body: {
    name: string;
    kind: string;
    config: Record<string, unknown>;
  }) =>
    request<DataSourceInfo>("/connections", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  testConnection: (id: number) =>
    request<{ ok: boolean }>(`/connections/${id}/test`, { method: "POST" }),
  deleteConnection: (id: number) =>
    request<{ deleted: boolean }>(`/connections/${id}`, { method: "DELETE" }),

  catalog: () => request<CatalogResponse>("/catalog"),
  refreshCatalog: () =>
    request<{ stores: number; links: number }>("/catalog/refresh", {
      method: "POST",
    }),

  submitQuery: (question: string) =>
    request<{ run_id: string }>("/query", {
      method: "POST",
      body: JSON.stringify({ question }),
    }),
  getQuery: (id: string) => request<RunRecord>(`/query/${id}`),
  streamUrl: (id: string) => `${API_BASE}/query/${id}/stream`,
  explainPlan: (plan: unknown) =>
    request<{
      steps: { id: string; produces: string; native_query: string }[];
      joins: { id: string; produces: string; native_query: string }[];
    }>("/plan/explain", { method: "POST", body: JSON.stringify({ plan }) }),

  evaluationSummary: () =>
    request<{ running: boolean; report: EvalReport | null }>(
      "/evaluation/summary",
    ),
  runEvaluation: () =>
    request<{ status: string }>("/evaluation/run", { method: "POST" }),
  evaluationRuns: () => request<EvaluationRun[]>("/evaluation/runs"),
};
