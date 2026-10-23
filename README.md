# CrossQuery

Natural-language querying across heterogeneous stores. An LLM compiles a
plain-English question into a validated, read-only execution plan; a
deterministic engine runs it across the connected databases and fuses the
results into one source-attributed answer.

> **Current scope:** PostgreSQL + MongoDB federation and local multimodal retrieval over images,
> audio, video and documents discovered from connected MinIO/S3 buckets. PostgreSQL/pgvector
> and Redis adapters are available.
> See [multimodal setup and API](docs/multimodal.md) for local inference and indexing.
> Oracle, semantic schema linking and production security remain future work.

## How it works

1. **Catalog** — connectors introspect each store and build a unified catalog
   (entities, attributes, sampled values). Deterministic heuristics propose
   candidate cross-store join keys.
2. **Plan** — the LLM receives the whole catalog and the question, and emits a
   `plan.v1` JSON document: a normalized relational-algebra operator tree, not
   native queries.
3. **Validate** — the plan is checked against the catalog (entities, columns,
   types, capabilities, read-only safety, join-key overlap). On failure the LLM
   self-corrects (max 2 retries).
4. **Execute** — connectors compile each store-local step into native SQL or
   Mongo syntax; the engine performs cross-store hash joins in Python.
5. **Fuse** — rows are compiled into an attributed report with an optional
   short LLM-written summary.

The LLM never touches the databases directly.

## Repository layout

```
backend/    FastAPI service: connectors, catalog, planner, validator, executor, API, tests
frontend/   Next.js dashboard (App Router, Tailwind v4, React Flow, Monaco, Recharts)
infra/      Docker Compose for the stores
dataset/    Synthetic dataset generator + ground-truth query suite
docs/       plan-spec.md (design record) · architecture.md (full internals, no prior knowledge assumed)
DESIGN.md   UI design tokens (Mistral-inspired; source of truth for the frontend)
```

## Prerequisites

- Docker + Docker Compose
- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Node.js 20+ and npm
- FFmpeg + ffprobe for audio/video extraction

## Quick start

1. **Configure.** Copy the environment template and add your LLM key:

   ```bash
   cp .env.example .env
   # edit .env and set OPENAI_API_KEY (plus OPENAI_BASE_URL / LLM_MODEL if needed)
   ```

2. **Start the stores** (PostgreSQL on 55432, MongoDB on 27018):

   ```bash
   docker compose -f infra/docker-compose.yml up -d
   ```

3. **Generate the dataset** (seeds both stores and writes ground truth):

   ```bash
   cd backend && uv sync --extra multimodal && uv run --extra multimodal python ../dataset/generate.py --seed 7
   ```

4. **Run the backend** (port 8000):

   ```bash
   cd backend && uv run --extra multimodal uvicorn app.main:app --reload
   ```

   On first start the catalog is introspected automatically. You can also
   refresh it from the Catalog screen or `POST /catalog/refresh`.

5. **Run the frontend** (port 3001):

   ```bash
   cd frontend && npm install && npm run dev -- --port 3001
   ```

   Open http://localhost:3001.

## Try it

Ask, for example:

> Compile the case file for claim CL-2024-00001: the claim, its policyholder
> email, and adjuster notes.

The **Ask** screen streams live step status; **Plan** shows the React Flow graph,
the generated SQL/Mongo per step, and the raw `plan.v1` JSON; **Catalog** shows
the unified schema and candidate links; **Evaluation** runs the ground-truth
suite and charts correctness and latency.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | liveness |
| GET/POST | `/connections` | list / add data sources |
| POST | `/connections/{id}/test` | test connectivity |
| DELETE | `/connections/{id}` | remove a source |
| GET | `/catalog` | unified catalog |
| POST | `/catalog/refresh` | re-introspect all sources |
| POST | `/query` | submit a question → `{run_id}` |
| GET | `/query/{run_id}` | status, plan, traces, result, metrics |
| GET | `/query/{run_id}/stream` | SSE live progress |
| POST | `/plan/explain` | native query text for each plan step |
| POST | `/evaluation/run` | run the ground-truth suite |
| GET | `/evaluation/summary` | latest evaluation report |
| GET | `/evaluation/runs` | run history |

## Tests

```bash
cd backend && uv run pytest        # unit + DB integration (skips if stores are down)
cd backend && uv run ruff check .  # lint
cd frontend && npm run lint
cd frontend && npm run build
```

## Evaluation result

The 22-query ground-truth suite scores **plan validity 1.00, mean result score 1.00 (22/22
perfect)**, averaging ~4.5 s planning and ~150 ms execution per query. Planning is stochastic
(the endpoint forces the default temperature), so repeated runs may occasionally need one
self-correction.

## Notes

- The Docker data-root on this machine is on an NTFS/fuseblk volume, which cannot
  `chown`; the compose file therefore uses bind mounts under `data/` on the ext4
  filesystem. Named volumes fail there.
- The LLM key is required for the planner. Without it, `/query` fails gracefully
  with `OPENAI_API_KEY is not set`, and the evaluation suite cannot run.
