# Local multimodal retrieval

CrossQuery indexes images, spoken audio, video frames/transcripts, and documents locally. The
library is a virtual read-only query source named `media:library/assets`. Search works without an
LLM key; asking for a combined database/media report uses the existing configured planner.

## Run locally

Install FFmpeg (including ffprobe) and the CPU inference extra, then start the existing API:

```bash
cd backend
uv sync --extra multimodal
uv run --extra multimodal uvicorn app.main:app --reload --port 8000
```

The normal API still needs its PostgreSQL catalog; start the original stores with
`docker compose -f infra/docker-compose.yml up -d`. The multimodal library itself defaults to
SQLite plus files under `data/multimodal/`. Models download on their first use to `data/models/`;
after they are cached, inference runs locally without a hosted AI service. CPU threads default to
2, and one local indexing worker runs at a time. Use one Uvicorn worker for this local queue.

Open `/multimodal` in the Next.js dashboard. Upload files, optionally associate them with
`entity_type=claim` and an exact claim number as `entity_id`, and wait for status `ready` before
searching. Uploading returns immediately with status `queued`. The page polls persisted job
status, shows errors, and supports reindexing and removing assets. The Ask screen can include
matching evidence alongside database rows; the Plan screen shows semantic retrieval nodes.

## Modules and behavior

| Module | Responsibility |
|---|---|
| `multimodal/storage.py` | Local objects or MinIO; cached source files for HTTP range playback |
| `multimodal/repository.py` | Persistent asset/job state, model signatures, vectors and exact metadata filters |
| `multimodal/extraction.py` | Text chunks, PDF pages, DOCX text, OCR images, FFmpeg frames and audio |
| `multimodal/inference.py` | Lazy, serialized CPU model loading and inference |
| `multimodal/service.py` | Upload limits, job lifecycle, atomic index replacement and search ranking |
| `multimodal/worker.py` | Optional Redis/RQ worker entry point |
| `multimodal/connector.py` | Read-only `semantic_search` connector for existing query plans |
| `multimodal/evaluation.py` | Precision@k, recall@k, reciprocal rank and search latency |
| `multimodal/routes.py` | HTTP contract, source streaming, asset management and retrieval |

Images and sampled video frames use `sentence-transformers/clip-ViT-B-32`. Text chunks, OCR text
and timestamped Whisper transcripts use `sentence-transformers/all-MiniLM-L6-v2`. Audio uses
`faster-whisper` with `tiny.en` on CPU/int8. RapidOCR handles images and scanned PDF pages. The
models are configurable; changing an embedding model requires reindexing existing assets.

Text queries are encoded into each active embedding space independently. Filtering by modality
and entity happens before vector search. Results are deduplicated by asset, with supporting
page/timestamp excerpts retained. Cross-space results use reciprocal rank fusion (constant 60),
since raw CLIP and sentence cosine scores are not directly comparable. The displayed similarity
is a cosine score for the matched evidence, not a probability or correctness percentage.

Supported formats: PNG/JPEG/WebP/BMP; WAV/MP3/M4A/OGG/FLAC; MP4/WebM/MOV/MKV;
TXT/Markdown/CSV/JSON/PDF/DOCX. Limits: 100 MB per asset, 20 million pixels per image, 100 PDF
pages, 500,000 extracted characters per text chunking input, 600 seconds per audio/video asset,
and at most 32 sampled video frames (defaults). Decoding support depends on the installed FFmpeg
build. Video sampling includes the start and samples every 5 seconds, increasing the interval for
long clips to respect the frame cap. Speech retrieval searches what was said; environmental
sound classification is not implemented. Video retrieval does not analyze every frame.

Asset transitions are `queued → indexing → ready` or `failed`. Index replacement and the ready
transition are one database transaction. Local startup recovers interrupted jobs. Failures are
stored with their error, and reindexing retries them. Deleting a library upload removes its
managed object; deleting a MinIO import removes only its index record, preserving the source.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/multimodal/status` | Counts, model names, supported formats and configured adapters |
| POST | `/multimodal/assets` | Multipart upload: `file`, optional `entity_type`, `entity_id`; returns 202 |
| GET | `/multimodal/assets?limit=100&offset=0` | Asset library and status counts |
| GET | `/multimodal/assets/{id}` | Persisted asset/job status and errors |
| GET | `/multimodal/assets/{id}/content` | Original source; HTTP range requests supported |
| POST | `/multimodal/assets/{id}/reindex` | Queue a new index attempt; returns 202 |
| DELETE | `/multimodal/assets/{id}` | Remove library entry and its managed upload |
| POST | `/multimodal/import` | Index an existing configured MinIO bucket object by `object_key` |
| POST | `/multimodal/search` | Text-to-media retrieval with exact metadata filters |
| POST | `/multimodal/search/image` | Multipart reference-image retrieval, optional `top_k` |
| POST | `/multimodal/evaluation` | Evaluate labeled queries using relevant asset IDs |

```bash
curl -F file=@accident-photo.jpg -F entity_type=claim -F entity_id=CL-2024-00001 \
  http://localhost:8000/multimodal/assets
curl -H 'Content-Type: application/json' \
  -d '{"query":"vehicle collision damage","top_k":10,"modalities":[],"entity_type":"claim","entity_id":"CL-2024-00001"}' \
  http://localhost:8000/multimodal/search
```

`POST /multimodal/evaluation` accepts `{"cases":[{"query":"accident damage","top_k":5,
"relevant_asset_ids":["<asset-id>"]}]}`. Precision@k uses k as its denominator; recall uses the
number of labeled relevant assets. Expected IDs must exist and be ready. Reports include each
query's retrieved asset IDs, all three quality metrics and measured retrieval latency.

## Federated plans

The existing `plan.v1` schema supports a `semantic_search` step:

```json
{
  "id": "media",
  "store": "media:library",
  "entity": "assets",
  "op": "semantic_search",
  "params": {"semantic": {
    "query": "accident photographs and statements",
    "top_k": 10,
    "entity_type": "claim",
    "entity_id": "CL-2024-00001"
  }},
  "select": [],
  "depends_on": [],
  "produces": "evidence"
}
```

Returned columns include `asset_id`, `name`, `modality`, `claim_no`, `entity_type`, `entity_id`,
`excerpt`, `source`, `content_url`, `score`, `start`, `end`, and `page`. `claim_no` is populated
when the asset is explicitly associated with an entity of type `claim`. This allows ordinary
validated joins such as `claims.claim_no = evidence.claim_no`. The media catalog and candidate
links are included automatically; no editable database connection is created for this virtual
source. Plans and explanations show the retrieval operation, and SSE traces use existing events.
The fused response adds a `media` evidence list which persists with the run.

## Optional MinIO, pgvector and Redis

```bash
docker compose -f infra/docker-compose.yml --profile multimodal up -d --build
```

This adds PostgreSQL/pgvector on 55433, MinIO on 59000 (console 59001), and Redis on 56379.
MinIO is built locally from a pinned upstream community source release, because its old public
container images are unavailable. The first build downloads Go dependencies and takes longer.
No existing PostgreSQL data directory is changed to a different image.

Set these variables in `.env` to select the adapters:

```dotenv
MULTIMODAL_DATABASE_URL=postgresql+psycopg://crossquery:crossquery@localhost:55433/multimodal
MULTIMODAL_STORAGE=minio
MULTIMODAL_QUEUE=redis
MULTIMODAL_REDIS_URL=redis://localhost:56379/0
MINIO_ENDPOINT=localhost:59000
MINIO_ACCESS_KEY=crossquery
MINIO_SECRET_KEY=crossquery-local-dev
MINIO_BUCKET=crossquery-media
```

Restart the API and start the queue worker with the same `.env`:

```bash
cd backend
uv run --extra multimodal rq worker crossquery-media --url redis://localhost:56379/0 \
  --worker-class rq.worker.SimpleWorker
```

The bucket is created if absent. Uploads are managed objects; `/multimodal/import` references
existing objects without modifying them. Cache keys include the object's ETag, so reindexing sees
changed content. PostgreSQL automatically enables the vector extension, stores model-specific
vectors, and performs exact cosine ordering with pgvector; SQLite performs exact cosine search
in Python. Both implementations apply the same filters and deduplication. Approximate indexes
and large-library query optimization remain later work.

## Verification

```bash
cd backend
uv run --extra multimodal pytest
# Include real model downloads/inference, pgvector, MinIO, Redis and the standard source stores:
RUN_MEDIA_MODELS=1 RUN_MEDIA_INFRA=1 HF_HUB_DISABLE_XET=1 uv run --extra multimodal pytest
```

Standard tests use injected inference adapters to validate failure/retry behavior, metadata
filtering, ranking, source streaming, job recovery, API validation, federation/SSE and persistence.
Real-model smoke tests check semantic text ranking, CLIP image ranking, scanned-document OCR,
Whisper transcription and indexing/retrieval. Their public speech fixture downloads from
whisper.cpp into ignored `data/` on the first opt-in run. Infrastructure tests use a temporary
PostgreSQL database, unique MinIO bucket and isolated Redis database 15. Start the Compose
profile and seed the original synthetic stores with `dataset/generate.py` before the full run.

## Primary implementation references

- [Sentence Transformers image search](https://sbert.net/examples/sentence_transformer/applications/image-search/README.html)
- [faster-whisper CPU inference](https://github.com/SYSTRAN/faster-whisper)
- [pgvector SQLAlchemy support](https://github.com/pgvector/pgvector-python)
- [RQ queues and workers](https://python-rq.org/docs/)
- [Pinned MinIO source release](https://github.com/minio/minio/releases/tag/RELEASE.2025-10-15T17-29-55Z)

Frontend checks (after the backend gate succeeds):

```bash
cd frontend
npm ci
npx playwright install chromium
npm run lint
npx tsc --noEmit
npm run build
npm run test:e2e
```

The local dev/build scripts explicitly use Next.js's Webpack mode to avoid the Turbopack CSS
worker permission failure on this host. Browser tests start or reuse the local API and dashboard,
exercise uploads/search/reindex/removal, reference-image retrieval, invalid uploads, a fused SSE
answer, and mobile layout. They create isolated test assets and remove them after each test.
Screenshots and traces are written to ignored `frontend/test-results/`.
