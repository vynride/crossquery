# CrossQuery — Design & Plan Specification

Record of the agreed design. Supersedes earlier notes where they conflict.

## 1. Scope

**Product:** CrossQuery — ask one plain-English question; an LLM compiles it into a validated,
read-only execution plan; a deterministic engine runs it across connected databases and fuses the
results into one source-attributed answer.

**MVP scope**

- Sources: **PostgreSQL**, **MongoDB**, and the virtual **media:library** source.
- Data: structured/text plus images, audio, video and documents; see [multimodal.md](multimodal.md).
- Natural language: English.
- Read-only. No writes, no DDL.
- Single user. No auth.

**Explicitly out of scope (future):** Oracle, semantic schema linking, AI/cost-based query
optimization, non-English, production security and multi-user. Query execution remains read-only;
multimodal discovery indexes existing connected MinIO/S3 objects, with automatic sync and
read-only source access. MinIO connections are managed in the Connections tab.

## 2. Architecture

```
Next.js dashboard
  └─ REST + SSE (CORS) ─► FastAPI
                            ├─ API layer
                            ├─ Planner (LLM, structured output)
                            ├─ Validator (+ self-correction loop)
                            ├─ Executor (app-layer hash join)
                            ├─ Catalog (introspection + candidate links)
                            └─ Connectors: PostgresConnector, MongoConnector
                                  ├─ PostgreSQL (data + catalog DB)
                                  └─ MongoDB
```

## 3. Intermediate representation (IR)

The LLM emits a **normalized relational-algebra operator tree**, not native queries. Each connector
compiles operators into native SQL / Mongo syntax. This keeps plans store-agnostic, validatable,
and visualizable.

**Operators:** `scan`, `filter`, `project`, `sort`, `limit`, `aggregate`, `group_by`, `semantic_search`; cross-source
`join` and `lookup` nodes are represented in the plan's top-level `joins` list. A join entry's
`op` is `join` (default) or `lookup`; both use deterministic engine-side key matching. A lookup
defaults to left-outer semantics; either operation can specify `type` as `inner` or `left`.

**Predicates:** `eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `in`, `contains`, `starts_with`, `is_null`,
plus nested boolean `and` / `or` / `not` expressions using a `predicates` array.

Cross-store `join` and `lookup` are executed by the engine in Python (fetch per store, hash-join on
declared keys), never pushed to a store.

**Execution order.** Steps and joins form one DAG. The engine topologically orders every node by
its inputs (a step's `depends_on`, a join's left/right aliases), so a step may depend on a join's
output (e.g. aggregate a joined result, then filter it — the HAVING pattern). The result root is
the one `produces` alias no join or step consumes.

**Join keys.** When a join's two key columns share a name, the merged row exposes that column once,
unqualified, so later steps and joins can reference it unambiguously. Non-key columns stay
qualified by their source alias.

**Normalization.** Before validation the planner maps `depends_on` entries that reference a step
`id` onto that step's `produces` alias, since the intent is unambiguous.

## 4. `plan.v1` schema

Versioned Pydantic model, shared with the frontend (generated TS types).

```json
{
  "version": "1.0",
  "question": "Compile the case file for claim CL-2024-18342.",
  "intent": "Gather claim, policyholder, policy, payments and adjuster notes for one claim.",
  "steps": [
    {
      "id": "s1",
      "store": "postgres:insurance",
      "entity": "claims",
      "op": "filter",
      "params": { "where": [{ "column": "claim_no", "op": "eq", "value": "CL-2024-18342" }] },
      "select": ["claim_id", "claim_no", "policy_id", "claim_date", "amount", "status"],
      "depends_on": [],
      "produces": "claims_rows"
    },
    {
      "id": "s2",
      "store": "mongo:insurance",
      "entity": "adjuster_notes",
      "op": "filter",
      "params": { "where": [{ "column": "claim_no", "op": "eq", "value": "CL-2024-18342" }] },
      "select": ["adjuster_name", "note", "created_at", "tags"],
      "depends_on": [],
      "produces": "notes_rows"
    }
  ],
  "joins": [
    {
      "op": "join",
      "left": "claims_rows.claim_no",
      "right": "notes_rows.claim_no",
      "type": "left",
      "produces": "joined"
    }
  ],
  "fusion": {
    "format": "report",
    "order_by": "claim_date",
    "attribution": true,
    "summary": true
  }
}
```

- `steps` are operator nodes; a step's input is named by `depends_on` (empty = `scan` of `entity`).
- `joins` are cross-store edges keyed on `produces` aliases.
- `fusion.summary: true` enables the short LLM narrative (grounded strictly in returned rows).
- `fusion.attribution: true` requires every rendered value to carry its source store.
- `fusion.format: "table"` returns rows without the narrative summary; `"report"` includes it.
- `fusion.order_by` sorts the final rows by the named column in ascending order.

## 5. Connector interface

```python
class BaseConnector(ABC):
    name: str
    kind: str  # "postgres" | "mongo"

    def test_connection(self) -> bool: ...
    def introspect(self) -> CatalogFragment: ...
    def capabilities(self) -> set[Operator]: ...
    def fetch(self, step: Step) -> QueryResult: ...      # runs one store-local step
    def explain(self, step: Step) -> str: ...            # native query text for the Monaco panel
```

- `PostgresConnector` — SQLAlchemy Core; compiles IR to SQL; enforces read-only (SELECT only).
- `MongoConnector` — PyMongo; compiles IR to `find` / `aggregate`; read-only.
- `QueryResult`: `columns`, `rows`, `row_count`, `native_query`, `elapsed_ms`.

## 6. Catalog schema (PostgreSQL `catalog` database)

| Table | Columns |
|---|---|
| `datasources` | id, name, kind, config_json, status, created_at |
| `entities` | id, datasource_id, name, kind (`table`/`collection`), row_estimate, sample_json |
| `attributes` | id, entity_id, name, data_type, nullable, is_key_candidate, sample_values_json |
| `candidate_links` | id, left_entity_id, left_attribute, right_entity_id, right_attribute, score, method |
| `runs` | id, question, plan_json, status, error, created_at, planning_ms, execution_ms, subquery_count, row_counts_json |

**Entity linking (no embeddings):** deterministic heuristics (normalized name match, type
compatibility, sampled-value overlap) populate `candidate_links`. The LLM planner receives the
whole catalog and selects/confirms links. The validator checks the chosen keys actually overlap
before execution.

## 7. LLM integration

- OpenAI-compatible endpoint, env-configured: `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `LLM_MODEL`.
- Structured outputs (`response_format: json_schema`) force a valid `plan.v1`.
- The planner receives the **whole catalog** (small at two stores).
- **Self-correction:** on validation failure, re-prompt with the error; max **2** retries, then fail.
- The LLM never touches the databases directly.

## 8. Validation rules

1. Referenced stores / entities / attributes exist in the catalog.
2. Attribute types are compatible with each predicate/aggregate.
3. Every operator is in the target connector's `capabilities()`.
4. Read-only only (no write/DDL operators).
5. Join keys exist and have compatible types.
6. Join keys have overlapping sampled values (enforced only when both samples have ≥ 20 values,
   since small samples miss the intersection by chance).
7. Every `produces` alias contributes to the final result — no disconnected step or join.

## 9. API contract (FastAPI)

| Method | Path | Purpose |
|---|---|---|
| POST | `/connections` | add a data source |
| GET | `/connections` | list sources |
| POST | `/connections/{id}/test` | test connectivity |
| DELETE | `/connections/{id}` | remove a source |
| GET | `/catalog` | unified catalog (entities, attributes, links) |
| POST | `/catalog/refresh` | re-introspect all sources |
| POST | `/query` | submit a question → `{run_id}` |
| GET | `/query/{run_id}` | status, plan, validation, result, metrics |
| GET | `/query/{run_id}/stream` | SSE: `plan_ready`, `step_started`, `step_finished`, `done`, `error` |
| GET | `/evaluation/runs` | run history + metrics |
| GET | `/health` | liveness |

## 10. Dataset (synthetic insurance)

**PostgreSQL `insurance`**

| Table | Rows | Key fields |
|---|---|---|
| `policyholders` | 500 | policyholder_id, full_name, email, phone, address, date_of_birth |
| `policies` | 700 | policy_id, policyholder_id, policy_type, premium, start_date, end_date, status |
| `claims` | 1000 | claim_id, claim_no (`CL-2024-#####`), policy_id, claim_date, amount, status, description |
| `payments` | 2000 | payment_id, policy_id, amount, payment_date, method, status |

**MongoDB `insurance`**

| Collection | Rows | Fields |
|---|---|---|
| `adjuster_notes` | 1500 | _id, claim_no, adjuster_name, note, created_at, tags[] |
| `correspondence` | 800 | _id, claim_no, channel, sender_email, subject, body, sent_at |

**Deliberate schema mismatch** to exercise entity linking: Postgres uses `claim_id` (surrogate) +
`claim_no`; Mongo references `claim_no`. Postgres `policyholders.email` vs Mongo
`correspondence.sender_email`.

**Ground truth:** ~25 NL queries spanning single-store, cross-store join, aggregation, and
entity-resolution cases, each with its expected result set. Generator writes directly into the
stores via the connectors and dumps ground truth to `dataset/generated/`.

## 11. Evaluation metrics

- **Plan validity** — fraction of generated plans that pass validation.
- **Result correctness** — returned rows vs ground-truth expected rows.
- **Planning latency** — LLM + validation time.
- **Execution latency** — engine time.
- **Sub-query count** — number of store-local queries issued.

Multimodal precision@k, recall@k, reciprocal rank and latency are exposed by
`POST /multimodal/evaluation`; see [multimodal.md](multimodal.md).

## 12. UI (Next.js App Router + Tailwind + shadcn/ui)

Light-only, following `DESIGN.md` (source of truth). Fraunces display / Inter UI / JetBrains Mono
code. Orange `#fa520f` primary, cream surfaces, sunset-stripe accent bar (top + footer). Minimal
semantic status colors (green done, red failed, amber running, neutral pending).

| Screen | Contents |
|---|---|
| **Connections** | list/add/test/remove the two stores; cream form panel |
| **Catalog** | unified schema browser: entities per store, attributes + types, highlighted candidate links |
| **Ask** | prompt input, live step status via SSE, final report (LLM summary + attributed tables) |
| **Plan** | React Flow DAG of steps/joins, read-only Monaco per step, raw `plan.v1` JSON viewer |
| **Evaluation** | Recharts: plan validity, correctness, latency across the query suite |

## 13. Build order

1. Dataset generator
2. Connectors (Postgres, Mongo)
3. Catalog + introspection
4. Planner + validator
5. Executor
6. API (REST + SSE)
7. UI
8. Evaluation harness

Each layer gets real data to test against before the next is built.

## 14. Environment

- Docker Compose (`infra/`): Postgres on **55432** (data + `catalog` DB), Mongo on **27018**,
  512 MB cap each.
- Backend: `uv` + `uvicorn` on **8000**.
- Frontend: `npm` + Next dev on **3001** (3000 is taken by bun).
- Host constraint: low free RAM; DBs containerized, apps run locally for hot reload.
