<p align="center">
  <img src="frontend/public/logo.svg" alt="CrossQuery" width="88" height="88" />
</p>

<h1 align="center">CrossQuery</h1>

<p align="center">
  <em>One question, every data source.</em>
</p>

<p align="center">
  <img alt="Version" src="https://img.shields.io/badge/version-0.1.0-fa520f?style=flat-square" />
  <img alt="Next.js" src="https://img.shields.io/badge/Next.js-16-black?style=flat-square&logo=nextdotjs&logoColor=white" />
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" />
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white" />
  <img alt="MongoDB" src="https://img.shields.io/badge/MongoDB-47A248?style=flat-square&logo=mongodb&logoColor=white" />
  <img alt="MinIO" src="https://img.shields.io/badge/MinIO-S3-C72E49?style=flat-square&logo=minio&logoColor=white" />
  <img alt="Docker" src="https://img.shields.io/badge/Docker-Compose-2496ED?style=flat-square&logo=docker&logoColor=white" />
</p>

---

Ask a plain-English question across PostgreSQL, MongoDB and media stored in connected MinIO/S3
buckets. CrossQuery generates a validated, read-only plan, executes database queries and semantic
retrieval, and returns an answer with source attribution, tables and supporting media.

**Current workflow:** connect an existing object store in **Connections**. CrossQuery discovers
its images, audio, videos and documents, then keeps their search index synchronized automatically.
The bucket remains the source of truth. Discovery, reindexing and disconnecting preserve its objects.

## Features

- PostgreSQL and MongoDB introspection, unified catalog and heuristic candidate join links.
- LLM planning with structured output, plan validation and up to two correction retries.
- Engine-side joins/lookups and post-join filters, grouping, aggregation and ordering.
- MinIO/S3 connections with bucket/prefix discovery, browsing and automatic incremental sync.
- Local CLIP image/video-frame search, sentence embeddings, Whisper transcription and document OCR.
- Text or reference-image retrieval with source, modality and entity filters.
- Claim-linked evidence, source links, page numbers, timestamps and audio/video playback.
- Live SSE progress, plan visualization, native query explanations and persisted run reports.
- Structured-query evaluation and multimodal precision@k, recall@k and reciprocal-rank metrics.

The application is currently single-user and English-focused. Oracle, semantic schema linking,
cost-based optimization and production security remain future work. Embeddings are implemented
for media retrieval; schema linking still uses deterministic heuristics.

## How it works

1. **Connect and discover.** Register PostgreSQL/MongoDB sources or an existing MinIO bucket in
   Connections. Bucket discovery queues supported objects for indexing.
2. **Index media.** A local worker extracts document text, OCR, speech transcripts and video
   frames. CPU models embed that evidence; vectors and source references persist in the index.
3. **Plan and validate.** The LLM receives the catalog and emits `plan.v1`, including
   `semantic_search` steps when media is needed. Validation checks references, capabilities and joins.
4. **Execute.** Connectors query each source; the deterministic engine runs the DAG and joins rows
   with media references, including claim-number matches.
5. **Present.** The dashboard displays tables, an optional grounded summary and attributed media.
   Direct multimodal search works without an LLM key; natural-language planning requires one.

Local files are a cache for source objects and models. The default index uses SQLite; PostgreSQL
with pgvector and Redis/RQ indexing are available through configuration.

## Local setup

Run the following commands from the repository root, using separate terminals for the API and UI.
Prerequisites: Docker/Compose, Python 3.12+ and [uv](https://docs.astral.sh/uv/), Node.js 20+,
FFmpeg and ffprobe. CPU inference has been verified with Python 3.13.

1. **Configure the application.**

   ```bash
   cp .env.example .env
   ```

   Set `OPENAI_API_KEY`, `OPENAI_BASE_URL` and `LLM_MODEL` for Ask and structured evaluation.
   To use Amazon Bedrock instead, set `LLM_PROVIDER=bedrock`, `AWS_REGION`, `LLM_MODEL` (for
   example `openai.gpt-oss-120b-1:0`) and either `AWS_BEARER_TOKEN_BEDROCK` or IAM access keys.
   Direct media discovery, indexing and search use local models and do not require that key.

2. **Start the local stores.**

   ```bash
   docker compose -f infra/docker-compose.yml --profile multimodal up -d --build
   ```

   The first MinIO build compiles a pinned community source release. The profile starts MinIO,
   pgvector and Redis alongside the original PostgreSQL/MongoDB stores; using pgvector/Redis in
   the app is optional.

3. **Install the backend and seed the structured demo.**

   ```bash
   uv sync --project backend --python 3.13 --extra multimodal
   uv run --project backend --extra multimodal python dataset/generate.py --seed 7
   ```

   The generator recreates the synthetic insurance tables/collections and writes the 22-query
   ground-truth suite under ignored `dataset/generated/`.

4. **Start the API on port 8000.**

   ```bash
   uv run --project backend --extra multimodal uvicorn app.main:app \
     --app-dir backend --reload --reload-dir backend --port 8000
   ```

5. **Start the dashboard on port 3001.**

   ```bash
   npm --prefix frontend ci
   npm --prefix frontend run dev -- --port 3001
   ```

6. **Connect your existing bucket.** Open [Connections](http://localhost:3001/connections), select
   **MinIO · multimodal object store**, and supply its endpoint, existing bucket, read credentials,
   optional prefix and TLS setting. Discovery starts immediately; automatic sync defaults to 60 seconds.
   Browse objects and track indexing in [Multimodal → Sources & evidence](http://localhost:3001/multimodal).

Models download on first use to ignored `data/models/` and run locally on CPU. The default is two
CPU threads and one local indexing worker. New, modified and removed objects update the index;
failed or incomplete scans never prune existing evidence. Object-store credentials are redacted from
listing responses. Disconnecting removes the source's index records and preserves bucket contents.

### Optional local media demo

With the API and local MinIO running, seed the datastore and connect it using a read-only demo account:

```bash
PYTHONPATH=backend uv run --project backend --extra multimodal python dataset/generate_media.py \
  --include-audio --connect
```

The seeder writes directly to local MinIO independently of the application. It creates these five
objects under `crossquery-media/crossquery-demo/`:

| Relative object key | Content |
|---|---|
| `claims/CL-2024-00001/accident-report.txt` | Synthetic collision report |
| `claims/CL-2024-00001/collision-illustration.png` | Generated blue-car collision illustration |
| `claims/CL-2024-00001/scanned-statement.pdf` | Scanned synthetic insurance statement |
| `claims/CL-2024-00001/blue-car-scene.webm` | Three-second synthetic video |
| `reference/jfk-public-speech.wav` | Public speech reference for transcription/retrieval |

The first four are linked to claim `CL-2024-00001`; the speech is a separate reference. These are
labeled demonstration fixtures, rather than actual claim evidence. Search for “blue car collision”
or filter by that claim number once indexing is ready.

For realistic evidence across more claims, then add openly licensed photos and a crash-test video
from Wikimedia Commons, plus two synthetic claimant voicemails (macOS `say`):

```bash
PYTHONPATH=backend uv run --project backend --extra multimodal python dataset/seed_public_media.py
```

Files are matched to auto, home, health and travel claims in the seeded database and stored under
the same connected prefix, so the next sync indexes them. Each object's source page, author and
license are kept as object metadata and in `dataset/generated/public-media-attribution.json`.
Try “hail damage on a roof”, “house destroyed by fire” or “pipe burst kitchen flooded”.

### Services and ports

| Service | Local address |
|---|---|
| Dashboard | http://localhost:3001 |
| API / interactive API documentation | http://localhost:8000 / http://localhost:8000/docs |
| PostgreSQL insurance + catalog | `localhost:55432` |
| MongoDB insurance | `localhost:27018` |
| MinIO object API / console | `localhost:59000` / http://localhost:59001 |
| Optional media PostgreSQL/pgvector | `localhost:55433` |
| Optional indexing Redis | `localhost:56379` |

See [the multimodal guide](docs/multimodal.md#indexqueue-configuration) for pgvector/Redis settings
and the separate RQ worker command. Saved source connections resume synchronization on API startup.

## Dashboard

| Screen | Purpose |
|---|---|
| **Ask** | Submit a question, follow SSE execution and view the attributed answer with supporting media |
| **Multimodal** | Search connected evidence, select a source, browse bucket objects and inspect/sync indexing |
| **Plan** | React Flow DAG, SQL/Mongo/semantic explanations and raw plan JSON |
| **Catalog** | Database schema, the virtual `media:library/assets` source and candidate links |
| **Connections** | Add/test/remove PostgreSQL or MongoDB connections; connect/test/disconnect MinIO buckets |
| **Evaluation** | Structured-query suite, correctness/latency charts and run history |

Try asking: “Compile the case file for claim CL-2024-00001, including its policyholder email,
adjuster notes and associated media.” Direct media search is available on the Multimodal page.

## API overview

The Connections screen combines structured-source endpoints with the multimodal source API.
FastAPI's complete interactive contract is available at [localhost:8000/docs](http://localhost:8000/docs).

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness |
| GET/POST | `/connections` | List/add PostgreSQL and MongoDB connections |
| POST / DELETE | `/connections/{id}/test` / `/connections/{id}` | Test/remove a structured source |
| GET / POST | `/catalog` / `/catalog/refresh` | Inspect/refresh the unified catalog |
| POST | `/query` | Submit a question; returns `run_id` |
| GET | `/query/{id}` / `/query/{id}/stream` | Read a report / follow SSE progress |
| POST | `/plan/explain` | Explain plan steps |
| POST | `/evaluation/run` | Run the structured ground-truth suite |
| GET | `/evaluation/summary` / `/evaluation/runs` | Evaluation report / persisted run history |
| GET/POST | `/multimodal/sources` | List/connect existing MinIO/S3 buckets |
| POST | `/multimodal/sources/{id}/test` / `/multimodal/sources/{id}/sync` | Test read access / queue discovery |
| GET | `/multimodal/sources/{id}/objects` | Browse keys and index status with pagination |
| DELETE | `/multimodal/sources/{id}` | Disconnect and remove its index records |
| GET | `/multimodal/status` / `/multimodal/assets` | Index/source status / discovered assets |
| GET | `/multimodal/assets/{id}` / `/multimodal/assets/{id}/content` | Asset status / original source bytes |
| POST | `/multimodal/assets/{id}/reindex` | Reindex an object |
| POST | `/multimodal/search` / `/multimodal/search/image` | Text/reference-image retrieval |
| POST | `/multimodal/evaluation` | Evaluate labeled retrieval cases |

[Connection payloads, search filters, metadata conventions and limits](docs/multimodal.md#api)
are documented in the detailed guide.

## Verification

The original database demo must be seeded for its integration tests. The full backend gate also
requires the multimodal Compose profile and permits cached model/fixture downloads.

```bash
# Standard backend suite; external-model/infrastructure tests are opt-in.
uv run --project backend --extra multimodal pytest backend/tests

# Full backend gate, including real models, pgvector, MinIO and Redis.
RUN_MEDIA_MODELS=1 RUN_MEDIA_INFRA=1 HF_HUB_DISABLE_XET=1 \
  uv run --project backend --extra multimodal pytest backend/tests

```

Run frontend checks from `frontend/` in a separate terminal:

```bash
cd frontend
npm run lint
npx tsc --noEmit
npm run build
npx playwright install chromium
npm run test:e2e
```

Browser tests seed a temporary MinIO bucket directly,
connect it through the UI, and clean up the fixture bucket and connections. Screenshots/traces go
to ignored `frontend/test-results/`. Local dev and build scripts use Webpack to avoid the host's
Turbopack CSS-worker permission error.

**Last implementation verification (2026-10-23):** 50 backend tests passed without skips;
6 browser tests passed; lint, TypeScript and the production build passed. The earlier structured
22-query evaluation recorded 1.00 validity and mean score; that historical result does not measure
multimodal retrieval quality. Use `/multimodal/evaluation` with labeled relevant asset IDs for that.

## Project map and documentation

```text
backend/app/multimodal/     Source connections, sync, extraction, models, vectors, retrieval and API
backend/app/               Catalog, planner, validator, connectors, executor, fusion and run history
backend/tests/             Unit, API, federation, model and infrastructure tests
frontend/                  Six-screen Next.js dashboard and browser tests
infra/                     Store services and pinned MinIO source build
dataset/generate.py        Structured insurance dataset and ground truth
dataset/generate_media.py  Independent local MinIO demo seeder
docs/                      Design, architecture and multimodal implementation guides
```

- [Multimodal guide](docs/multimodal.md): connections, sync behavior, models, API and configuration.
- [Architecture and internals](docs/architecture.md): execution, catalog, persistence and module map.
- [Plan specification](docs/plan-spec.md): IR, validation and current design contract.
- [Frontend guide](frontend/README.md): dashboard development, theme and browser verification.
- [Original project proposal](synopsis.md): broader vision, including features still unimplemented.
- [Design tokens](DESIGN.md): the cream/orange theme, typography and layout conventions.
