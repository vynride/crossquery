import type { MediaEvidence, MediaSearch } from "./media-types";

export type Predicate = { column: string; op: string; value: unknown };
export type SortKey = { column: string; direction: "asc" | "desc" };
export type Aggregation = {
  func: string;
  column: string | null;
  alias: string;
};

export type StepParams = {
  semantic?: MediaSearch | null;
  where: Predicate[];
  sort: SortKey[];
  limit: number | null;
  group_by: string[];
  aggregations: Aggregation[];
};

export type PlanStep = {
  id: string;
  store: string;
  entity: string;
  op: string;
  params: StepParams;
  select: string[];
  depends_on: string[];
  produces: string;
};

export type PlanJoin = {
  left: string;
  right: string;
  type: "inner" | "left" | null;
  op?: "join" | "lookup";
  produces: string;
};

export type Plan = {
  version: string;
  question: string;
  intent: string;
  steps: PlanStep[];
  joins: PlanJoin[];
  fusion: {
    format: string;
    order_by: string | null;
    attribution: boolean;
    summary: boolean;
  };
};

export type StepTrace = {
  step_id: string;
  op: string;
  store: string;
  entity: string;
  status: "pending" | "running" | "done" | "failed";
  native_query: string;
  row_count: number;
  elapsed_ms: number;
  error: string | null;
};

export type RunMetrics = {
  planning_ms: number;
  execution_ms: number;
  subquery_count: number;
  total_rows: number;
  retries: number;
  valid: boolean;
};

export type FusionResult = {
  media?: MediaEvidence[];
  question: string;
  intent: string;
  summary: string;
  sources: string[];
  final_alias: string;
  columns: string[];
  column_sources: Record<string, string[]>;
  rows: Record<string, unknown>[];
  row_count: number;
  attribution: boolean;
};

export type RunRecord = {
  id: string;
  question: string;
  status: string;
  plan: Plan | null;
  validation_error: string | null;
  traces: StepTrace[];
  result: FusionResult | null;
  metrics: RunMetrics;
  error: string | null;
};

export type AttributeInfo = {
  name: string;
  data_type: string;
  nullable: boolean;
  is_key_candidate: boolean;
  sample_values: unknown[];
};

export type EntityInfo = {
  name: string;
  kind: string;
  row_estimate: number | null;
  attributes: AttributeInfo[];
};

export type CatalogFragment = {
  store: string;
  kind: string;
  entities: EntityInfo[];
};

export type CandidateLink = {
  left_entity: string;
  left_attribute: string;
  right_entity: string;
  right_attribute: string;
  score: number;
  method: string;
};

export type DataSourceInfo = {
  id: number;
  name: string;
  kind: string;
  status: string;
  config: Record<string, unknown>;
};

export type CatalogResponse = {
  datasources: DataSourceInfo[];
  stores: CatalogFragment[];
  links: CandidateLink[];
};

export type EvalResult = {
  id: string;
  question: string;
  category: string;
  status: string;
  score: number;
  row_count: number;
  planning_ms: number;
  execution_ms: number;
  subquery_count: number;
  retries: number;
  error: string | null;
};

export type EvalReport = {
  results: EvalResult[];
  summary: {
    queries: number;
    plan_validity: number;
    mean_score: number;
    perfect: number;
    mean_planning_ms: number;
    mean_execution_ms: number;
  };
};

export type EvaluationRun = {
  id: string;
  question: string;
  status: string;
  created_at: string | null;
  planning_ms: number;
  execution_ms: number;
  subquery_count: number;
  total_rows: number;
};
