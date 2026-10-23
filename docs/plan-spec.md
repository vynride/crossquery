# CrossQuery — Design & Plan Specification

Record of the agreed design. Supersedes earlier notes where they conflict.

## 1. Scope

**Product:** CrossQuery — ask one plain-English question; an LLM compiles it into a validated,
read-only execution plan; a deterministic engine runs it across connected databases and fuses the
results into one source-attributed answer.

**Implemented scope**

- Sources: **PostgreSQL**, **MongoDB**, and the virtual **media:library** source.
- Data: structured/text plus images, audio, video and documents; see [multimodal.md](multimodal.md).
- Natural language: English.
- Read-only source access. The app writes its own catalog, cache, index and run history.
- Single user. No auth.

**Explicitly out of scope (future):** Oracle, semantic schema linking, AI/cost-based query
optimization, non-English, production security and multi-user. Query execution remains read-only;
multimodal discovery indexes existing connected MinIO/S3 objects, with automatic sync and
read-only source access. MinIO connections are managed in the Connections tab.

## 2. Architecture

```text
Next.js dashboard (Ask / Multimodal / Plan / Catalog / Connections / Evaluation)
  └─ REST + SSE ─► FastAPI
                   ├─ Catalog → Planner → Validator → Executor → Fusion
                   │                                  ├─ PostgreSQL / MongoDB
                   │                                  └─ media:library/assets
                   └─ MinIO/S3 source connections → periodic discovery
                        └─ indexing worker → OCR / CLIP / sentence models / Whisper
                             ├─ source references + vectors: SQLite or PostgreSQL/pgvector
                             └─ cached object bytes; optional Redis/RQ indexing queue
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

Versioned Pydantic model in `backend/app/models/plan.py`, with maintained frontend types in
`frontend/lib/types.ts` and `frontend/lib/media-types.ts`.

```json
{
  "version": "1.0",
  "question": "Show claim CL-2024-00001 with its adjuster notes and matching media.",
  "intent": "Join the claim, adjuster notes and connected-bucket evidence.",
  "steps": [
    {
      "id": "s1",
      "store": "postgres:insurance",
      "entity": "claims",
      "op": "filter",
      "params": {
        "where": [
          {
            "column": "claim_no",
            "op": "eq",
            "value": "CL-2024-00001"
          }
        ]
      },
      "select": [
        "claim_no",
        "amount",
        "status"
      ],
      "depends_on": [],
      "produces": "claim_rows"
    },
    {
      "id": "s2",
      "store": "mongo:insurance",
      "entity": "adjuster_notes",
      "op": "filter",
      "params": {
        "where": [
          {
            "column": "claim_no",
            "op": "eq",
            "value": "CL-2024-00001"
          }
        ]
      },
      "select": [
        "claim_no",
        "note"
      ],
      "depends_on": [],
      "produces": "notes_rows"
    },
    {
      "id": "s3",
      "store": "media:library",
      "entity": "assets",
      "op": "semantic_search",
      "params": {
        "semantic": {
          "query": "vehicle collision evidence",
          "top_k": 10,
          "entity_type": "claim",
          "entity_id": "CL-2024-00001"
        }
      },
      "select": [],
      "depends_on": [],
      "produces": "evidence"
    }
  ],
  "joins": [
    {
      "left": "claim_rows.claim_no",
      "right": "notes_rows.claim_no",
      "type": "left",
      "produces": "claim_notes"
    },
    {
      "left": "claim_notes.claim_no",
      "right": "evidence.claim_no",
      "type": "left",
      "produces": "case_file"
    }
  ],
  "fusion": {
    "format": "report",
    "order_by": null,
    "attribution": true,
    "summary": true
  }
}
```

- `steps` are operator nodes; `depends_on` names an upstream input. Empty dependencies mean a
  source-local operation, including `semantic_search` for media.
- `joins` are cross-store edges keyed on `produces` aliases.
- `fusion.summary: true` enables the short LLM narrative (grounded strictly in returned rows).
- `fusion.attribution: true` requires every rendered value to carry its source store.
- `fusion.format: "table"` returns rows without the narrative summary; `"report"` includes it.
- `fusion.order_by` sorts the final rows by the named column in ascending order.
- `semantic_search` requires `params.semantic` and no `depends_on`. It uses its own `top_k`,
  `modalities`, `source_id`, `entity_type`, `entity_id` and `min_score` filters; normal step
  `where`/`sort`/`limit`/aggregation parameters are rejected for that operation.
- Media rows include `asset_id`, `claim_no`, `name`, `modality`, `source`, `content_url`, `excerpt`,
  `score`, `page`, `start` and `end`. Source metadata or object paths supply entity associations.
- The media connector always queries connected-store evidence. The fused report's `media` list
  provides deduplicated evidence references, alongside table `column_sources` attribution.

## 5. Connector interface

```python
class BaseConnector(ABC):
    name: str
    kind: str  # "postgres" | "mongo" | "media"

    def test_connection(self) -> bool: ...
    def introspect(self) -> CatalogFragment: ...
    def capabilities(self) -> set[Operator]: ...
    def fetch(self, step: Step) -> QueryResult: ...      # runs one store-local step
    def explain(self, step: Step) -> str: ...            # native query text for the Monaco panel
```

- `PostgresConnector` — SQLAlchemy Core; compiles IR to SQL; enforces read-only (SELECT only).
- `MongoConnector` — PyMongo; compiles IR to `find` / `aggregate`; read-only.
- `MediaConnector` — exposes connected bucket evidence as `media:library/assets`, accepts
  `semantic_search`, and returns source-attributed rows for the same executor/join interface.
- `QueryResult`: `columns`, `rows`, `row_count`, `native_query`, `elapsed_ms`.

## 6. Catalog schema (PostgreSQL `catalog` database)

| Table | Columns |
|---|---|
| `datasources` | id, name, kind, config_json, status, created_at |
| `entities` | id, datasource_id, name, kind (`table`/`collection`), row_estimate, sample_json |
| `attributes` | id, entity_id, name, data_type, nullable, is_key_candidate, sample_values_json |
| `candidate_links` | id, left_entity, left_attribute, right_entity, right_attribute, score, method |
| `runs` | id, question, plan_json, result_json, traces_json, status, error, created_at, planning_ms, execution_ms, subquery_count, total_rows, retries, valid |

**Entity linking (no embeddings):** deterministic heuristics (normalized name match, type
compatibility, sampled-value overlap) populate `candidate_links`. The LLM planner receives the
whole catalog and selects/confirms links. The validator checks the chosen keys actually overlap
before execution.

### Multimodal index and source records

The media repository uses SQLite by default or a configured PostgreSQL/pgvector database:

| Table | Purpose |
|---|---|
| `media_sources` | Per-bucket endpoint/credentials/prefix, connection state, sync attempts and discovery counts |
| `media_assets` | Original object key/URI, source ID, ETag/revision, claim/entity metadata, indexing status and fingerprint |
| `media_segments` | Model/space-specific vectors, extracted text and page/timestamp references |

Connections, catalog and index state are separate: MinIO connections use `/multimodal/sources`,
while the query catalog exposes the virtual `media:library/assets` entity. Discovery is automatic
and incremental; source access uses read operations. Failed listings do not prune the index, and
revision checks prevent stale indexing jobs from replacing a newer revision. Source credentials
are redacted from listing responses. See [multimodal.md](multimodal.md) for lifecycle details.

## 7. LLM integration

- OpenAI-compatible endpoint, env-configured: `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `LLM_MODEL`.
- Structured output requests use `response_format: json_schema`, with JSON-mode fallback for
  unsupported endpoints. Pydantic parsing and plan validation check the response.
- The planner receives the **whole catalog**, including the virtual media source.
- **Self-correction:** on validation failure, re-prompt with the error; max **2** retries, then fail.
- The LLM never touches the databases directly.

## 8. Validation rules

1. Referenced stores / entities / attributes exist in the catalog.
2. Predicate, projection, sort, group and aggregate column references exist; boolean expressions
   have valid arity.
3. Every operator is in the target connector's `capabilities()`.
4. Read-only only (no write/DDL operators).
5. Join keys exist and have compatible types.
6. Join keys have overlapping sampled values (enforced only when both samples have ≥ 20 values,
   since small samples miss the intersection by chance).
7. Every `produces` alias contributes to the final result — no disconnected step or join.
8. Semantic steps include search parameters, use a supporting connector and have no dependencies
   or ordinary step filter/sort/aggregation parameters.

## 9. API contract (FastAPI)

| Method | Path | Purpose |
|---|---|---|
| POST | `/connections` | add a PostgreSQL/MongoDB source |
| GET | `/connections` | list structured-source connections |
| POST | `/connections/{id}/test` | test connectivity |
| DELETE | `/connections/{id}` | remove a source |
| GET | `/catalog` | unified catalog (entities, attributes, links) |
| POST | `/catalog/refresh` | re-introspect all sources |
| POST | `/query` | submit a question → `{run_id}` |
| GET | `/query/{run_id}` | status, plan, validation, result, metrics |
| GET | `/query/{run_id}/stream` | SSE: `plan_ready`, `step_started`, `step_finished`, `done`, `error` |
| GET | `/evaluation/runs` | run history + metrics |
| GET | `/health` | liveness |
| POST | `/plan/explain` | SQL/Mongo/semantic explanations |
| POST | `/evaluation/run` | run the structured suite |
| GET | `/evaluation/summary` | latest structured evaluation report |
| GET/POST | `/multimodal/sources` | list/connect existing buckets |
| POST | `/multimodal/sources/{id}/test` | test read access |
| POST | `/multimodal/sources/{id}/sync` | queue incremental discovery |
| GET | `/multimodal/sources/{id}/objects` | paginated object browsing |
| DELETE | `/multimodal/sources/{id}` | disconnect and remove index records |
| GET | `/multimodal/status` | source/index status and model configuration |
| GET | `/multimodal/assets` | discovered asset list and indexing state |
| GET | `/multimodal/assets/{id}` | asset state |
| GET | `/multimodal/assets/{id}/content` | original source bytes with HTTP range support |
| POST | `/multimodal/assets/{id}/reindex` | retry indexing |
| POST | `/multimodal/search` | text retrieval with source/entity/modality filters |
| POST | `/multimodal/search/image` | reference-image query |
| POST | `/multimodal/evaluation` | labeled retrieval quality metrics |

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

**Ground truth:** 22 NL queries spanning single-store, cross-store join, aggregation, and
entity-resolution cases, each with its expected result set. The generator seeds the stores with their native drivers and writes
ground truth to `dataset/generated/`.

### Connected MinIO demo

`dataset/generate_media.py --include-audio --connect` seeds the local object store independently
and registers a read-only source connection. Under `crossquery-media/crossquery-demo/` it writes
four synthetic claim objects (TXT report, PNG illustration, scanned PDF, three-second WebM) for
`CL-2024-00001`, plus a separate JFK public-speech WAV reference. These are demo fixtures;
source objects are discovered by the app after connection. See [the root setup](../README.md#optional-local-media-demo).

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
| **Connections** | PostgreSQL/MongoDB registration and existing MinIO bucket connections; test/disconnect |
| **Catalog** | unified schema browser: entities per store, attributes + types, highlighted candidate links |
| **Ask** | prompt, SSE progress, summary, attributed tables and supporting media |
| **Multimodal** | source-filtered search, reference-image queries, bucket browsing, sync state and discovered evidence |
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
- Multimodal Compose profile: MinIO API **59000**, console **59001**, optional media pgvector **55433**,
  optional Redis **56379**. MinIO is built from a pinned community source release.
- Default media index/cache: ignored `data/multimodal/`; downloaded CPU models: `data/models/`.
- Local inference: CLIP, MiniLM sentence embeddings, faster-whisper `tiny.en`, RapidOCR and FFmpeg.
- Source discovery is periodic (60 seconds by default); indexing uses one local worker or Redis/RQ.
- See [multimodal.md](multimodal.md#indexqueue-configuration) for adapters, bootstrap variables and workers.

Last implementation verification on 2026-10-23: **50 backend tests, 6 browser tests**, plus frontend
lint, TypeScript and production build. The full backend gate includes real models and store services.
