# CrossQuery — Architecture and Internals

This document explains, from first principles, how CrossQuery is built and how it turns a
plain-English question into rows and media references retrieved across databases and connected object stores. It assumes **no prior
knowledge** of databases, query languages, or language models. Read it top to bottom, or jump to
the section you need.

- [1. What CrossQuery is](#1-what-crossquery-is)
- [2. Background concepts](#2-background-concepts)
- [3. The problem it solves](#3-the-problem-it-solves)
- [4. The big picture](#4-the-big-picture)
- [5. The data](#5-the-data)
- [6. The catalog](#6-the-catalog)
- [7. The plan (plan.v1)](#7-the-plan-planv1)
- [8. How a query is parsed — the full pipeline](#8-how-a-query-is-parsed--the-full-pipeline)
- [9. Connectors: compiling the plan into native queries](#9-connectors-compiling-the-plan-into-native-queries)
- [10. The executor in detail](#10-the-executor-in-detail)
- [11. The API](#11-the-api)
- [12. The frontend](#12-the-frontend)
- [13. The dataset generator](#13-the-dataset-generator)
- [14. Every ground-truth query explained](#14-every-ground-truth-query-explained)
- [15. Evaluation metrics and scoring](#15-evaluation-metrics-and-scoring)
- [16. Testing](#16-testing)
- [17. Configuration and running](#17-configuration-and-running)
- [18. Limitations and future work](#18-limitations-and-future-work)
- [19. File map and glossary](#19-file-map-and-glossary)

---

## 1. What CrossQuery is

CrossQuery is a **read-only query engine for several databases at once**. You type a question in
English:

> Compile the case file for claim CL-2024-00001: the claim, its policyholder email, and adjuster
> notes.

It figures out which databases hold the pieces, writes queries for each, runs them, combines the
results, and shows attributed tables, supporting media and an optional short written summary.

The key idea is **separation of powers**:

- A **language model** proposes structured JSON plans and can summarize returned rows. It does
  not issue datastore calls.
- The **engine** validates and executes the declared operations. Connectors, joins and vector
  ranking are controlled by code; fixed local embedding models encode media and search queries.

This split is what makes the system auditable and safe: the AI can be wrong, but it cannot run
anything the validator rejects, and it can never issue a write.

---

## 2. Background concepts

You can read the rest of this document with just these ideas.

**Database.** A program that stores data and answers questions about it. This project uses two
kinds:

- **Relational (PostgreSQL).** Data lives in **tables** with fixed **columns** (like a spreadsheet).
  You query it with **SQL**, e.g. `SELECT policy_id FROM policies WHERE status = 'active'`. Rows
  are structured and every column has a type (`text`, `integer`, `numeric`, `date`, ...).
- **Document (MongoDB).** Data lives in **collections** of **documents**. A document is JSON-like
  and does not need a fixed shape. You query it with method calls, e.g.
  `db.adjuster_notes.find({claim_no: "CL-2024-00001"})`.

**Schema.** The description of what is stored: table/collection names, column/field names, and
their types. Knowing the schema is the prerequisite for writing any query.

**Natural language.** English. The user should not need to know SQL or Mongo syntax.

**Large language model (LLM).** A program that predicts text. Given a carefully written
instruction (the **prompt**) and the schema, it can produce a plan. It is powerful but
non-deterministic: asked twice, it may answer slightly differently. This project constrains it by
demanding a fixed JSON shape and by validating the result.

**Structured output.** A mode where the LLM must return JSON matching a given schema. We use it so
the plan always parses into the same object.

**JSON.** A text format for nested data: `{"key": "value", "list": [1, 2, 3]}`. The plan is JSON.

**Read-only.** We only ever read. No `INSERT`, `UPDATE`, `DELETE`, or schema changes. This is
enforced in the validator and in the connectors.

**Federation.** Answering one question from several independent databases. CrossQuery is a
federated engine: it queries each store separately and joins the results itself.

---

## 3. The problem it solves

Real organisations keep related facts in different systems. A claim lives in PostgreSQL; the
adjuster's notes live in MongoDB. Answering one question means knowing both schemas, writing two
different query languages, matching records across them (the claim number might be named
`claim_no` in one place and `claimNumber` in another), and assembling the answer by hand.

CrossQuery automates all of that: discover the schemas, plan the queries, validate the plan, run
it, match records across stores, and present one attributed answer — without the user knowing any
schema or query language.

---

## 4. The big picture

```text
Browser: Next.js :3001 (Ask / Multimodal / Plan / Catalog / Connections / Evaluation)
  └─ REST + SSE ─► FastAPI :8000
                   ├─ Catalog → Planner → Validator → Executor → Fusion
                   │                                   ├─ PostgreSQL :55432
                   │                                   ├─ MongoDB :27018
                   │                                   └─ media:library/assets
                   └─ MinIO/S3 connection → periodic bucket discovery
                        └─ indexing worker → local CLIP / sentence models / OCR / Whisper
                             ├─ vectors + source/index state: SQLite or pgvector :55433
                             └─ local object cache; optional Redis/RQ :56379

Local object store: MinIO API :59000 / console :59001
```

The query engine and its indexing pipeline cooperate as follows:

1. **Connector layer** — one adapter per database kind, behind a common interface.
2. **Schema introspection + unified catalog** — crawl each store into a single metadata catalog.
3. **Planner** — the LLM turns the question + catalog into `plan.v1`.
4. **Validator** — checks the plan against the catalog before anything runs.
5. **Executor** — runs each store-local step, performs cross-store joins.
6. **Fusion** — compiles rows into one attributed answer.
7. **Evaluation** — scores structured-query correctness/latency and labeled media retrieval.
8. **Multimodal source discovery and indexing** — reads existing MinIO/S3 objects, tracks revisions
   and indexes image frames, transcripts, documents and OCR text.

The multimodal indexing pipeline is now implemented as `app/multimodal/`. See
[multimodal.md](multimodal.md) for extraction, models, storage, retrieval and API details.

---

## 5. The data

We generate a synthetic **insurance** dataset and split it across the two stores. The split is
deliberate: it forces the engine to join across stores.

### PostgreSQL — database `insurance`

| Table | Rows | Columns |
|---|---|---|
| `policyholders` | 500 | `policyholder_id` (PK), `full_name`, `email`, `phone`, `address`, `date_of_birth` |
| `policies` | 700 | `policy_id` (PK), `policyholder_id` (FK), `policy_type`, `premium`, `start_date`, `end_date`, `status` |
| `claims` | 1000 | `claim_id` (PK), `claim_no` (unique), `policy_id` (FK), `claim_date`, `amount`, `status`, `description` |
| `payments` | 2000 | `payment_id` (PK), `policy_id` (FK), `amount`, `payment_date`, `method`, `status` |

### MongoDB — database `insurance`

| Collection | Docs | Fields |
|---|---|---|
| `adjuster_notes` | 1500 | `claim_no`, `adjuster_name`, `note`, `created_at`, `tags[]` |
| `correspondence` | 800 | `claim_no`, `channel`, `sender_email`, `subject`, `body`, `sent_at` |

### The deliberate mismatch

Two facts about the same claim are stored differently in the two stores:

- PostgreSQL `claims` has **both** a surrogate `claim_id` (`CLM000001`) and a human-readable
  `claim_no` (`CL-2024-00001`).
- MongoDB collections reference the claim by **`claim_no` only**.
- The policyholder's email is `policyholders.email` in PostgreSQL but `correspondence.sender_email`
  in MongoDB.

So "the case file for a claim" cannot be produced by one database. The engine must discover that
`claims.claim_no` matches `adjuster_notes.claim_no`, and that `correspondence.sender_email` matches
`policyholders.email`. That discovery is the job of the catalog and the planner.

The structured dataset is produced by `dataset/generate.py`; see [§13](#13-the-dataset-generator).

### Connected object-store evidence

The optional `dataset/generate_media.py` seeder writes demo objects directly into local MinIO,
then can register a read-only connection. It creates `crossquery-media/crossquery-demo/` with a
TXT accident report, PNG collision illustration, scanned PDF and three-second WebM for claim
`CL-2024-00001`, plus a separate public-speech WAV reference. The app discovers those existing
objects through its connection; the bucket is the source of truth. The same workflow applies to
an existing external bucket or configured prefix. [multimodal.md](multimodal.md) documents formats,
metadata conventions and the seeder command.

---

## 6. The catalog

Before the engine can plan anything, it must know what exists. The **catalog** is that knowledge,
stored in a second PostgreSQL database called `catalog`.

### 6.1 Introspection

Each connector implements `introspect()`, which walks the store and returns a `CatalogFragment`:

- **PostgreSQL** (`app/connectors/postgres.py`): uses SQLAlchemy's inspector to list tables, columns
  and their types, plus primary keys. It also samples up to **100 distinct non-null values** per
  column (used later to verify join keys) and estimates row counts from `pg_class`.
- **MongoDB** (`app/connectors/mongo.py`): lists collections, reads up to **200 documents**, and
  infers each field's type by majority across documents. It records up to **100 sample values** per
  field. `_id` is skipped.

The result is a uniform shape regardless of the source:

```python
CatalogFragment(
  store="postgres:insurance", kind="postgres",
  entities=[
    EntityInfo(name="claims", kind="table", row_estimate=1000, attributes=[
      AttributeInfo(name="claim_no", data_type="text", is_key_candidate=True,
                    sample_values=["CL-2024-00001", ...]),
      ...
    ]),
    ...
  ],
)
```

### 6.2 Candidate cross-store links (entity linking without embeddings)

The hard part of federation is knowing which columns *mean the same thing*. We do **not** use
embeddings in this MVP. Instead `app/catalog/introspect.py` proposes links with three deterministic
signals:

1. **Type compatibility.** Each type is mapped to a group (`numeric`, `string`, `datetime`,
   `boolean`, `other`). Only same-group pairs are considered.
2. **Name similarity.** Column names are normalised (lower-cased, non-alphanumerics removed) and
   compared:
   - exact match after normalisation → `1.0`
   - one name is a suffix of the other (`email` / `emailAddress`) → `0.75`
   - otherwise, Jaccard overlap of word tokens → `0.4 + 0.4 × overlap`
3. **Value overlap.** The Jaccard similarity of the two sample-value sets (lower-cased strings):
   `|A ∩ B| / |A ∪ B|`.

The score is:

```
score = 0.6 × name_similarity + 0.4 × value_overlap     (when both sides have samples)
score = 0.7 × name_similarity                            (otherwise)
```

Links scoring `≥ 0.5` are kept. On our dataset this correctly produces:

```
postgres:insurance.claims.claim_no  ↔  mongo:insurance.adjuster_notes.claim_no   (0.60)
postgres:insurance.claims.claim_no  ↔  mongo:insurance.correspondence.claim_no   (0.60)
```

These are *candidates*, not decisions. The planner decides which to use, and the validator checks
that the chosen keys genuinely overlap before executing.

### 6.3 Catalog tables

`app/catalog/store.py` defines five tables in the `catalog` database:

| Table | Purpose |
|---|---|
| `datasources` | the registered connections (name, kind, config, status) |
| `entities` | one row per table/collection |
| `attributes` | one row per column/field, with type, key hint, sample values |
| `candidate_links` | the cross-store links from §6.2 |
| `runs` | history of every question answered, with metrics |

`POST /catalog/refresh` re-crawls structured stores and rebuilds their catalog records. The pipeline
also exposes the virtual `media:library/assets` entity and computes its candidate links at runtime.
MinIO connection state lives in `media_sources` in the separate media index repository. Asset and
segment tables track source keys, revisions, extraction results and vectors. The default index is
SQLite; a configured PostgreSQL backend stores vectors with pgvector. Original source files are
cached locally for decoding and range-based playback.

---

## 7. The plan (plan.v1)

The planner does not write SQL. It writes a **plan**: a small JSON document describing *what* to do,
not *how* to say it in a particular database. This intermediate representation (IR) is defined once
in `app/models/plan.py` and used by the validator, the executor, and the UI.

### 7.1 Operators

A plan is built from a fixed vocabulary of relational operators:

| Operator | Meaning |
|---|---|
| `scan` | read a table/collection |
| `filter` | keep rows matching predicates |
| `project` | keep only some columns |
| `sort` | order rows |
| `limit` | keep the first N rows |
| `aggregate` | compute `count`/`sum`/`avg`/`min`/`max`, optionally grouped |
| `group_by` | alias of `aggregate` with grouping |
| `semantic_search` | retrieve top-k connected-store media using `params.semantic` filters |

Filters use a fixed set of **predicates**:

| Predicate | Meaning |
|---|---|
| `eq`, `ne` | equal / not equal |
| `gt`, `gte`, `lt`, `lte` | comparisons |
| `in` | value is in a list |
| `contains` | case-insensitive substring |
| `starts_with` | case-insensitive prefix |
| `is_null` | value is missing |
| `and`, `or`, `not` | combine nested predicates via a `predicates` list |

Aggregations are `count`, `sum`, `avg`, `min`, `max`. A `count` with `column: null` counts rows.

Cross-source `join` and `lookup` nodes are expressed in the top-level `joins` list. Both use
deterministic engine-side key matching; lookup is labeled separately in traces and the plan view.

### 7.2 The document

```jsonc
{
  "version": "1.0",
  "question": "Compile the case file for claim CL-2024-00001...",
  "intent": "Gather the claim, policyholder email and adjuster notes for one claim.",
  "steps": [
    {
      "id": "s1",                    // identifier for humans and debugging
      "store": "postgres:insurance", // which connector to use
      "entity": "claims",            // which table/collection
      "op": "filter",                // the operator
      "params": {
        "where": [{ "column": "claim_no", "op": "eq", "value": "CL-2024-00001" }],
        "sort": [], "limit": null, "group_by": [], "aggregations": []
      },
      "select": ["claim_id", "claim_no", "policy_id", "amount", "status"],
      "depends_on": [],              // names of upstream aliases (see below)
      "produces": "claims_rows"      // the name this step's output gets
    }
  ],
  "joins": [
    {
      "left": "claims_rows.claim_no",     // "<alias>.<column>"
      "right": "notes_rows.claim_no",
      "type": "left",                     // "inner" or "left"
      "produces": "case_file"
    }
  ],
  "fusion": { "format": "report", "order_by": null, "attribution": true, "summary": true }
}
```

Two vocabularies matter:

- A **step** has an `id` (e.g. `s1`) and a `produces` name (e.g. `claims_rows`). The `id` is just a
  label; the `produces` name is the alias other parts of the plan refer to.
- A **join** connects two aliases and produces a new one.

### 7.3 Column naming rules (important)

Because rows from different stores get combined, we need an unambiguous way to name columns. Three
rules govern this, and they are the same in the validator and the executor:

1. **Qualification.** When a join combines two inputs, each column is prefixed with its source
   alias: `claims_rows.amount`, `policy_rows.policy_id`. This prevents collisions.
2. **Suffix resolution.** When a plan refers to a bare column name like `amount`, the engine
   matches any key ending in `.amount` — but only if exactly one such key exists. This lets the LLM
   write natural references without tracking every prefix.
3. **Join-key collapse.** When a join's two key columns have the *same* name (`claim_no` on both
   sides), the merged row exposes that column **once, unqualified** (`claim_no`). The join
   guarantees the two values are equal, so keeping both would create ambiguity for later steps.

### 7.4 The result root

A plan may chain several joins. The final answer is the alias that is produced but never consumed
by anything else — the unique **sink**. `final_alias()` in `app/models/plan.py` computes it, and
`contributing_aliases()` walks the graph backwards to find everything that feeds it. The validator
requires that every produced alias contributes to the final result; otherwise the plan is rejected
as disconnected.

---

## 8. How a query is parsed — the full pipeline

This is the heart of the system. A question travels through six stages.

### Stage 0 — the question arrives

`POST /query {"question": "..."}` starts a run. The backend assigns a run id and returns it
immediately; the work continues on a background thread so the browser can watch it live.

### Stage 1 — catalog → prompt

`Planner.plan()` renders the whole catalog into text: every store, entity, attribute, type, key
hint, and sample values, followed by the candidate links. On our two-store catalog this is small
enough to send in full (a larger system would retrieve a relevant slice).

```
STORE postgres:insurance (postgres)
  ENTITY claims (table, ~1000 rows)
    - claim_id: text [key] e.g. ['CLM000001', ...]
    - claim_no: text [key] e.g. ['CL-2024-00001', ...]
    - policy_id: text e.g. ['POL00411', ...]
    ...
STORE mongo:insurance (mongo)
  ENTITY adjuster_notes (collection, ~1500 rows)
    - claim_no: string [key] e.g. ['CL-2024-00042', ...]
    ...
CANDIDATE CROSS-STORE LINKS
  postgres:insurance.claims.claim_no <-> mongo:insurance.adjuster_notes.claim_no (score 0.6)
  ...
```

The prompt also contains a fixed **system message** with the rules: use only catalog names, prefer
pushing filters into base steps, express cross-store relationships as joins, chain joins through
their `produces` aliases, use an aggregate for "how many" questions, and return only JSON. It
includes two worked examples (four-source chaining, and counting with a threshold).

### Stage 2 — the LLM writes the plan

The model is called with **structured output**: we pass the JSON schema of `plan.v1` and require a
matching object. If the endpoint does not support that mode, we fall back to JSON mode with the
schema embedded in the prompt. The result is parsed into a `Plan` object.

The model never sees the data and never sees a database connection — only the catalog text.

### Stage 3 — normalisation

LLMs make small slips. Before validation we run one deterministic repair
(`normalize_plan()`): if a step's `depends_on` lists a step **`id`** instead of its **`produces`**
alias, we map it across. The intent is unambiguous, so this is a safe fix.

### Stage 4 — validation

The `Validator` checks the plan against the catalog and the connectors. It builds, in one
topological pass, the schema of every alias (steps and joins together), and enforces:

1. the plan version is supported and has steps;
2. every `store` exists and every `entity` exists in it;
3. every referenced column exists (in the base entity, or upstream for chained steps);
4. every operator is supported by the target connector;
5. operations are read-only (there are no write operators at all);
6. join keys exist and have compatible types;
7. join keys have overlapping sampled values — but only when both samples have **≥ 20 values**, so
   small samples don't cause false rejections;
8. every produced alias contributes to the final result (no disconnected step or join).

The same pass validates that a step depending on a join's output is ordered after it — see
[§10](#10-the-executor-in-detail).

### Stage 5 — self-correction

If validation fails, the error message is appended to the prompt and the model is asked to fix the
plan. This repeats up to **2 times** (3 attempts total). If it still fails, the run is marked
`failed` with the validation error. This is the DIN-SQL-style "decompose and self-correct"
pattern.

### Stage 6 — execution

The validated plan is handed to the `Executor` ([§10](#10-the-executor-in-detail)), which runs
each store-local step through its connector, performs cross-store joins in Python, and returns the
final rows. The `Fusion` step then builds the answer ([§8.2](#82-fusion)).

### 8.1 A worked walkthrough

Take the case-file question. A real generated plan was:

```
steps:
  claim         scan  postgres:insurance/claims        select claim_id, claim_no, policy_id, ...
  policy        scan  postgres:insurance/policies      select policy_id, policyholder_id
  policyholder  scan  postgres:insurance/policyholders select policyholder_id, email
  adjuster_notes scan mongo:insurance/adjuster_notes   where claim_no = 'CL-2024-00001'

joins:
  claim.policy_id            = policy.policy_id              → claim_policy
  claim_policy.policyholder_id = policyholder.policyholder_id → case_identity
  case_identity.claim_no     = adjuster_notes.claim_no        → case_file
```

What happens:

1. The **validator** walks the graph. `claim_policy` is valid because both sides expose
   `policy_id`. `case_identity` references `claim_policy.policyholder_id`; after the first join the
   merged row has `policy.policyholder_id`, and suffix resolution finds it uniquely.
   `case_file` joins on `claim_no`, which both `case_identity` and `adjuster_notes` expose.
2. The **executor** runs the four base steps. The PostgreSQL steps compile to SQL; the MongoDB step
   compiles to a `find`. Then it runs the three joins as hash joins in Python.
3. **Fusion** returns 7 rows (the claim has 7 notes), with a summary naming the policyholder email.

### 8.2 Fusion

`Fusion.build()` produces the final payload:

- a **summary** — if an LLM is configured and `fusion.summary` is true, 2–3 sentences written
  strictly from the returned rows; otherwise a template ("Retrieved N rows from ...");
- the **sources** — which stores contributed;
- the **columns** and **rows** — qualified keys preserve source aliases after joins;
- **column_sources** — store attribution shown with table values when enabled;
- **media** — evidence references attached by the pipeline, with object source links, excerpts,
  pages/timestamps and modality-specific previews.

`fusion.format: "table"` suppresses the narrative, while `fusion.order_by` sorts the final rows.
New runs persist their plan, result, traces and retry/validity metrics for retrieval after restart.

---

## 9. Connectors: compiling the plan into native queries

A connector is an adapter between the neutral IR and one database's language. Both implement the
same interface (`app/connectors/base.py`):

```python
class BaseConnector(ABC):
    def test_connection(self) -> bool
    def introspect(self) -> CatalogFragment
    def capabilities(self) -> set[str]        # which operators this store supports
    def fetch(self, step: Step) -> QueryResult  # run one store-local step
    def explain(self, step: Step) -> str        # the native query text (for the UI)
```

### 9.1 PostgreSQL

`PostgresConnector` reflects the table with SQLAlchemy and builds a `SELECT`:

- predicates → SQLAlchemy expressions (`col == value`, `col.ilike('%x%')`, `col.in_([...])`, ...);
- `aggregate` → `func.count/sum/...` with optional `GROUP BY`;
- `sort` → `ORDER BY`; `limit` → `LIMIT`.

Example compilation (shown in the Plan screen):

```sql
SELECT public.claims.claim_no, public.claims.policy_id
FROM public.claims
WHERE public.claims.claim_no = 'CL-2024-00001'
```

Values are converted to JSON-safe types (`Decimal → float`, dates → ISO strings) on the way out.

### 9.2 MongoDB

`MongoConnector` compiles a step either to a `find` or to an aggregation pipeline:

- `filter`/`project`/`sort`/`limit` → `find(filter, projection).sort(...).limit(...)`;
- `aggregate`/`group_by` → a pipeline of `$match` → `$group` → `$project` → `$sort` → `$limit`.

Example compilation:

```javascript
db.adjuster_notes.find({'$and': [{'claim_no': 'CL-2024-00001'}]},
                       {'claim_no': 1, 'note': 1, '_id': 0})
```

Predicates map naturally: `eq → {f: v}`, `ne → {f: {$ne: v}}`, `in → {f: {$in: [...]}}`,
`contains → {f: {$regex: "v", $options: "i"}}`, and so on.

**Push-down vs. engine-side.** A step with an empty `depends_on` is a *base* step and is pushed to
the connector. A step with `depends_on` operates on rows that already exist in memory (the output
of another step or a join) and is evaluated by the engine in Python using the same operator
semantics. This is what lets a plan filter a join result or aggregate an aggregate.

---

### 9.3 Connected multimodal retrieval

`MediaConnector` implements the same read-only interface and supports `semantic_search` on
`media:library/assets`. Its search parameters include a query, top-k, modalities, source ID,
entity filters and minimum cosine score. The validator requires these parameters and rejects
ordinary filter/sort/aggregation fields or dependencies on a semantic step. Returned source-attributed
rows join with database rows using the same executor. The connector always queries connected evidence.

`SourceManager` verifies bucket read access and discovers objects independently of query execution.
Each source has its own endpoint, credentials, bucket, prefix and sync interval. It lists/stats
objects, queues new/changed versions and prunes disappeared index entries only after a complete scan.
Index jobs resolve object bytes through the asset's own source; stale revisions cannot overwrite
newer index results. Local startup recovers work; Redis/RQ is available for indexing workers.

CLIP encodes images and sampled video frames; MiniLM sentence embeddings encode documents, OCR and
Whisper transcripts. Queries search the relevant spaces, and reciprocal rank fusion combines ranks
without treating different models' cosine scores as calibrated probabilities. Claim numbers come
from object metadata or paths. See [the module guide](multimodal.md) for lifecycle, limits and APIs.

---

## 10. The executor in detail

`app/execution/executor.py`.

### 10.1 One graph, one order

Steps and joins are nodes in a single directed acyclic graph (DAG). A node's dependencies are:

- for a step: its `depends_on` aliases;
- for a join: the aliases in its `left` and `right` references.

The executor topologically orders all nodes, so a step that depends on a join's output runs *after*
that join. (An earlier version processed all steps before all joins, which silently broke
"aggregate the joined result, then filter it" plans. The unified order fixed that.)

### 10.2 Executing a node

- **Base step** (no dependencies): call `connector.fetch(step)`, record the native query and row
  count, count it as one sub-query.
- **Engine-side step** (has dependencies): concatenate the input rows, then apply `filter`,
  `aggregate`/`group_by`, `project`, `sort`, `limit` in order, using `app/execution/operators.py`.
- **Join**: a hash join (below).

### 10.3 Hash join

`hash_join(left_rows, right_rows, left_ref, right_ref, type)`:

1. Build an index of the right rows keyed by the normalised value of the right column.
2. For each left row, look up its key; for each match, emit a merged row.
3. For a `left` join, unmatched left rows are emitted with the right columns set to `null`.

Merging applies the naming rules from §7.3: columns are qualified by their source alias, and when
both key columns share a name the key is collapsed to a single unqualified column.

### 10.4 Live events

As each node runs, the executor emits `step_started` and `step_finished` events. The API turns
these into Server-Sent Events so the browser can show progress step by step. Events are:
`status`, `plan_ready`, `step_started`, `step_finished`, `done`, `error`.

---

## 11. The API

FastAPI query routes are defined in `app/api/routes.py`; source/media routes are in
`app/multimodal/routes.py`. Structured connections use `/connections`, while the same dashboard
registers MinIO connections through `/multimodal/sources`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | liveness check |
| GET | `/connections` | list registered data sources |
| POST | `/connections` | add a source (tests connectivity, records status) |
| POST | `/connections/{id}/test` | re-test a source |
| DELETE | `/connections/{id}` | remove a source |
| GET | `/catalog` | the unified catalog (entities, attributes, candidate links) |
| POST | `/catalog/refresh` | re-introspect every source |
| POST | `/query` | submit a question → `{run_id}` |
| GET | `/query/{run_id}` | status, plan, traces, result, metrics |
| GET | `/query/{run_id}/stream` | live progress as SSE |
| POST | `/plan/explain` | native query text for each step of a plan |
| POST | `/evaluation/run` | run the ground-truth suite in the background |
| GET | `/evaluation/summary` | latest evaluation report |
| GET | `/evaluation/runs` | history of answered questions with metrics |
| GET/POST | `/multimodal/sources` | list/connect existing object-store buckets |
| POST | `/multimodal/sources/{id}/test` / `/multimodal/sources/{id}/sync` | verify read access / queue discovery |
| GET | `/multimodal/sources/{id}/objects` | paginated bucket/prefix browsing |
| DELETE | `/multimodal/sources/{id}` | disconnect and remove index records, retaining source objects |
| GET | `/multimodal/status` / `/multimodal/assets` | source/index configuration and discovered evidence |
| GET | `/multimodal/assets/{id}` / `/multimodal/assets/{id}/content` | asset state / original bytes with HTTP ranges |
| POST | `/multimodal/assets/{id}/reindex` | retry indexing |
| POST | `/multimodal/search` / `/multimodal/search/image` | text/reference-image retrieval |
| POST | `/multimodal/evaluation` | labeled media retrieval metrics |

`POST /query` returns immediately; the pipeline runs on a thread and streams events. `GET
/query/{id}` returns the full record once finished, and falls back to the persisted `runs` row
after a restart.

---

## 12. The frontend

Next.js (App Router) + Tailwind v4, styled with the tokens in `DESIGN.md` (a warm, light,
Mistral-inspired system: cream surfaces, orange primary, Fraunces display type, a "sunset stripe"
accent). Six screens:

- **Ask** — the prompt box, live execution trace (fed by SSE), metrics, the fused answer, and a
  link to the plan, including source-attributed supporting media.
- **Plan** — the React Flow graph of steps and joins, the generated SQL/Mongo for each step
  (Monaco editor), and the raw `plan.v1` JSON.
- **Catalog** — the unified schema per store and the candidate cross-store links.
- **Connections** — add/test structured sources and connect/test/disconnect existing MinIO buckets.
- **Multimodal** — source/modality/entity-filtered search, reference-image queries, bucket browsing,
  sync controls, indexing state and original-object previews.
- **Evaluation** — run the ground-truth suite and chart score and latency; run history.

The browser talks to the backend directly over REST and SSE (CORS allows `localhost:3001`).

---

## 13. The dataset generator

`dataset/generate.py` (run with the backend's virtualenv) does three things:

1. **Generates** the synthetic data with a fixed random seed, so runs are reproducible.
2. **Seeds** PostgreSQL (creating tables, indexes, foreign keys) and MongoDB (dropping and
   recreating the collections, adding an index on `claim_no`).
3. **Writes the ground truth**: for each of the 22 queries it computes the expected result
   *directly in Python* from the generated data, and saves it to
   `dataset/generated/queries.json`. Because the same in-memory data is used to seed the stores and
   to compute the answers, the ground truth is exact by construction.

```bash
cd backend && uv run python ../dataset/generate.py --seed 7
```

---

## 14. Every ground-truth query explained

The suite has 22 questions across five categories. Each entry in `queries.json` records:

- `question` — the natural-language text sent to the engine;
- `category` — the kind of reasoning required;
- `mode` and `columns` — how the result is compared (see [§15](#15-evaluation-metrics-and-scoring));
- `expected` — the correct answer, computed from the data.

Below, "plan shape" is the kind of `plan.v1` the engine should produce.

### Single-store, PostgreSQL (q01–q05, q16, q17)

| ID | Question | Plan shape |
|---|---|---|
| q01 | List the policy IDs of all active policies. | one base step: `policies` filter `status = 'active'`, project `policy_id` |
| q02 | List the policy IDs of auto policies with a premium above 50000. | one base step: filter `policy_type = 'auto' AND premium > 50000` |
| q03 | List the claim numbers of all settled claims. | one base step: `claims` filter `status = 'settled'` |
| q04 | Show the claim details for claim CL-2024-00001. | one base step: filter `claim_no = 'CL-2024-00001'` |
| q05 | List all policies belonging to policyholder PH00069. | one base step: `policies` filter `policyholder_id = 'PH00069'` |
| q16 | List the policy IDs that have at least one failed payment. | one base step: `payments` filter `status = 'failed'`, project `policy_id` |
| q17 | Show all health policies with premium below 10000. | one base step: filter `policy_type = 'health' AND premium < 10000` |

These need no join. The connector compiles the filter into a single `SELECT ... WHERE`.

### Single-store, MongoDB (q06, q07, q14, q18)

| ID | Question | Plan shape |
|---|---|---|
| q06 | List the adjuster notes for claim CL-2024-00001. | one base step: `adjuster_notes` filter `claim_no = 'CL-2024-00001'` |
| q07 | List all correspondence sent via the email channel. | one base step: `correspondence` filter `channel = 'email'` |
| q14 | List the distinct email addresses that appear as correspondence senders. | one base step: `correspondence` project `sender_email` (distinctness handled by comparison) |
| q18 | List the adjuster notes that have the legal tag. | one base step: `adjuster_notes` filter `tags` contains `legal` |

These compile to `find(...)` (or an aggregation pipeline when grouping is involved).

### Single-store aggregate (q21, q22)

| ID | Question | Plan shape |
|---|---|---|
| q21 | How many claims are currently under review? | base step: `claims` filter `status = 'under_review'`; second step: `aggregate` with `count` |
| q22 | How many correspondence items are there in total? | one base step: `correspondence`; `aggregate` with `count` |

The prompt explicitly instructs the model to use an `aggregate` for "how many" questions rather than
returning the raw rows — a failure mode we saw and fixed.

### Cross-store join (q08–q13, q19, q20)

These are the interesting ones: the answer requires combining a PostgreSQL row with a MongoDB
document.

| ID | Question | Plan shape |
|---|---|---|
| q08 | Find all claims whose adjuster notes mention fraud. | `adjuster_notes` filter `note contains 'fraud'` → join with `claims` on `claim_no` |
| q09 | Find all claims that have adjuster notes tagged urgent. | `adjuster_notes` filter `tags contains 'urgent'` → join with `claims` on `claim_no` |
| q10 | Compile the case file for claim CL-2024-00001: the claim, its policyholder email, and adjuster notes. | four sources chained: claims ⨝ policies ⨝ policyholders, then ⨝ notes on `claim_no` |
| q11 | List the payment history for the policy of claim CL-2024-00001. | claims → policies on `policy_id` → payments on `policy_id` |
| q12 | Find policyholders who filed more than 4 claims. | claims ⨝ policies on `policy_id`, `aggregate` count grouped by `policyholder_id`, then a filter step on the count (the HAVING pattern) |
| q13 | List the claim numbers of all rejected claims that have adjuster notes. | `claims` filter `status = 'rejected'` ⨝ `adjuster_notes` on `claim_no` |
| q19 | List the policies and payment totals for policyholder PH00069. | policies filter by holder → payments, `aggregate` sum grouped by policy |
| q20 | Find the email addresses of policyholders who have an approved claim. | claims filter `status = 'approved'` → policies → policyholders, project `email` |

The join is executed by the engine (a hash join in Python), not by either database, because the
two sides live in different systems. The catalog's candidate links tell the planner that
`claims.claim_no` and `adjuster_notes.claim_no` are the same idea; the validator confirms their
values actually overlap before running.

### Entity resolution (q15)

| ID | Question | Plan shape |
|---|---|---|
| q15 | Which correspondence senders are also registered policyholders? | `correspondence` (Mongo) joined to `policyholders` (Postgres) on `sender_email = email` |

This is the purest test of entity linking: the same person is named differently in the two stores,
and the answer is the intersection.

---

## 15. Evaluation metrics and scoring

`app/evaluation/harness.py` runs every question through the full pipeline and scores it.

### 15.1 Comparing an answer to the ground truth

The engine returns rows with possibly different column names than the ground truth (the LLM chooses
aliases). So comparison is by **values**, using two modes:

- **`set`** — extract the values of the listed columns from every returned row (matching by exact
  name or unique suffix), build a set, and compare with the expected set using the **F1 score**
  (the harmonic mean of precision and recall). Exact match = 1.0.
- **`contains`** — check that every expected value appears somewhere in the result (in a listed
  column or anywhere among the scalar values). Score = fraction found. This tolerates extra columns
  and alias differences, and handles count queries where the expected value is a number.

### 15.2 Aggregate metrics

| Metric | Definition |
|---|---|
| **Plan validity** | fraction of questions whose plan passed validation and executed |
| **Mean score** | average per-query score (0–1) |
| **Perfect** | number of queries scoring ≥ 0.999 |
| **Mean planning latency** | average LLM + validation time |
| **Mean execution latency** | average engine time |

### 15.3 Earlier structured-query benchmark

```
queries: 22
plan_validity: 1.00
mean_score: 1.00   (22/22 perfect)
mean_planning_ms: ~4.5 s
mean_execution_ms: ~150 ms
```

These are recorded measurements from the earlier structured-only 22-query benchmark, not a
measurement of the current multimodal feature. Planning is stochastic and may need a correction.
Measure media retrieval separately with `/multimodal/evaluation`, using labeled relevant asset IDs
for precision@k, recall@k, reciprocal rank and latency.

---

## 16. Testing

The last implementation verification on 2026-10-23 passed **50 backend tests without skips** and
**6 browser tests**, plus frontend lint, TypeScript and the production build.

Backend coverage includes relational operators, validation, joins and planner correction;
PostgreSQL/MongoDB integrations; source discovery, revision changes, deletion and failed-scan
handling; schema migration, source isolation and credential redaction; API/range streaming,
SSE/federation/persistence; actual CPU models; pgvector and Redis; and MinIO retrieval with a
restricted read-only account whose write attempts are denied.

The standard suite opts out of real model/infrastructure tests unless enabled. For the full gate,
start the multimodal Compose profile, seed the structured demo and allow first-run model/fixture
downloads:

```bash
RUN_MEDIA_MODELS=1 RUN_MEDIA_INFRA=1 HF_HUB_DISABLE_XET=1 \
  uv run --project backend --extra multimodal pytest backend/tests
```

Frontend Playwright tests independently seed a temporary MinIO bucket, connect it through the UI,
and exercise discovery, filtered/reference-image search, missing-bucket errors, mobile layout and
fused-answer rendering. The SSE rendering case uses a controlled query response. See the
[root verification commands](../README.md#verification) and [frontend guide](../frontend/README.md).

---

## 17. Configuration and running

Everything is environment-driven (`.env` at the repo root; see `.env.example`):

| Variable | Meaning |
|---|---|
| `LLM_PROVIDER` | `openai` (OpenAI-compatible) or `bedrock` (Bedrock Converse API) |
| `LLM_MAX_TOKENS` | max output tokens per LLM call (default 8192) |
| `AWS_REGION`, `AWS_BEARER_TOKEN_BEDROCK` / `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Bedrock region and credentials |
| `OPENAI_API_KEY` | the LLM key (required for the planner with `LLM_PROVIDER=openai`) |
| `OPENAI_BASE_URL` | OpenAI-compatible endpoint |
| `LLM_MODEL` | model id |
| `CATALOG_DATABASE_URL` | the catalog database |
| `SRC_PG_*` | PostgreSQL connection |
| `SRC_MONGO_URI`, `SRC_MONGO_DB` | MongoDB connection |
| `CORS_ORIGINS` | allowed browser origins |
| `MULTIMODAL_DATABASE_URL` | media/source index database; empty selects local SQLite |
| `MULTIMODAL_QUEUE`, `MULTIMODAL_REDIS_URL` | local worker or Redis/RQ indexing |
| `MULTIMODAL_*_MODEL`, `MULTIMODAL_CPU_THREADS` | local inference model selection and CPU budget |
| `MULTIMODAL_AUTO_CONNECT`, `MINIO_*` | optional environment source bootstrap; dashboard connections are persisted separately |

Start-up order (commands from the repository root; API/UI run in separate terminals):

```bash
docker compose -f infra/docker-compose.yml --profile multimodal up -d --build
uv sync --project backend --python 3.13 --extra multimodal
uv run --project backend --extra multimodal python dataset/generate.py --seed 7
uv run --project backend --extra multimodal uvicorn app.main:app --app-dir backend --port 8000
npm --prefix frontend ci
npm --prefix frontend run dev -- --port 3001
```

Connect an existing bucket in Connections, or seed/connect the local demo after the API starts:

```bash
PYTHONPATH=backend uv run --project backend --extra multimodal python dataset/generate_media.py \
  --include-audio --connect
```

MinIO uses API/console ports 59000/59001; optional media pgvector and Redis use 55433/56379.
Models and cached objects live under ignored `data/`. Direct multimodal retrieval uses local models
without an LLM key; Ask requires the configured planner. See [multimodal.md](multimodal.md) for
read permissions, TLS, prefix selection, inference limits, source bootstrap and RQ commands.

A note on this machine: Docker's data-root lives on an NTFS/fuseblk volume that cannot `chown`, so
the compose file uses **bind mounts** under `data/` on the ext4 filesystem. Named volumes fail
there.

---

## 18. Limitations and future work

Remaining future work (multimodal retrieval is documented in [multimodal.md](multimodal.md)):

- **Oracle connector** — PostgreSQL, MongoDB and the virtual media library are implemented;
  MinIO object storage is available through the multimodal adapters.
- **Embedding-based entity linking** — linking is currently heuristic + LLM-confirmed.
- **Write operations** — the engine is read-only by construction.
- **AI/cost-based query optimisation** — plans are executed as written; no cost model yet.
- **Security and multi-user support** — current connections are for a local single-user deployment;
  authentication, tenant isolation and production secret management remain future work.
- **Non-English queries** — the current planner/transcription defaults target English.

Known behaviours to be aware of:

- Planning is stochastic (temperature is fixed by the endpoint), so a query can occasionally need
  its self-correction retry.
- Cross-store joins are performed in memory, which is fine for this data size but would need
  streaming or push-down at scale.

---

## 19. File map and glossary

### Where the code lives

```
backend/app/
  config.py                 settings from the environment
  main.py                   FastAPI app, startup, CORS
  pipeline.py               ties catalog → planner → validator → executor → fusion; run manager
  models/
    plan.py                 plan.v1 and its helper functions
    catalog.py              catalog data shapes
    results.py              run records, traces, metrics
  connectors/
    base.py                 the connector interface
    postgres.py             SQLAlchemy-based connector
    mongo.py                PyMongo-based connector
    registry.py             builds connectors from registered connections
  catalog/
    introspect.py           crawling + candidate-link heuristics
    store.py                catalog database tables
  planner/
    llm.py                  OpenAI-compatible client (structured + text)
    planner.py              prompt, structured output, normalisation, self-correction
    validator.py            all validation rules + topological ordering
  execution/
    operators.py            in-memory relational operators
    executor.py             DAG execution, hash join, column merging
    fusion.py               the final attributed answer
  multimodal/
    source_models.py        existing bucket connection inputs
    source_repository.py    persistent sources and incremental object identity
    sources.py              read-only browsing and automatic sync
    storage.py              source adapters and ETag-aware cache
    repository.py           persistent assets, revisions and vector segments
    extraction.py           text/OCR/audio/video extraction
    inference.py            lazy CPU model adapters
    service.py              indexing lifecycle and fused retrieval
    connector.py            semantic_search integration with query plans
    routes.py               source/index/search HTTP endpoints
    evaluation.py           labeled retrieval scoring
    worker.py               Redis/RQ indexing entry point
  api/routes.py             structured connection/query/evaluation endpoints
  evaluation/harness.py     ground-truth runner and scoring
dataset/generate.py         structured data + ground truth
dataset/generate_media.py   independent local MinIO fixtures + read-only connection
frontend/                   Next.js dashboard
infra/docker-compose.yml    PostgreSQL/MongoDB plus multimodal service profile
infra/minio/Dockerfile      pinned community MinIO source build
docs/multimodal.md          connected-store setup, sync, models and media API
docs/plan-spec.md           the concise design record
docs/architecture.md        this document
```

### Glossary

- **Alias** — the `produces` name of a step or join; how other parts of the plan refer to its
  output.
- **Base step** — a step with no `depends_on`; read directly from a store.
- **Catalog** — the unified metadata (entities, attributes, links) plus connection and run history.
- **Connector** — an adapter that compiles neutral operators into one database's native language.
- **DAG** — a directed acyclic graph; here, steps and joins ordered by their inputs.
- **Engine-side step** — a step that transforms in-memory rows rather than querying a store.
- **Ground truth** — the known-correct answer to a test question.
- **Hash join** — combining two row sets by building a lookup keyed on the join column.
- **IR (intermediate representation)** — the neutral plan format; here, `plan.v1`.
- **Join key** — the column(s) on which two row sets are matched.
- **plan.v1** — the JSON document the LLM produces and the engine executes.
- **Predicate** — a single filter condition.
- **Push-down** — sending work to the database instead of doing it in the engine.
- **Read-only** — only reads; no data modification.
- **Sink / result root** — the alias nothing else consumes; the final answer.
- **SSE (Server-Sent Events)** — a one-way stream from server to browser used for live progress.
- **Structured output** — requiring the LLM to return JSON matching a schema.

- **Source revision** — the observed object version used to avoid stale indexing writes.
- **pgvector** — PostgreSQL vector storage and cosine ordering for the optional media index.
- **Reciprocal rank fusion** — combines per-model result ranks into one media result list.
