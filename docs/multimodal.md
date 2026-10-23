# Multimodal retrieval from connected object stores

CrossQuery connects to an **existing MinIO or S3-compatible bucket**, discovers supported media,
and indexes that content for semantic retrieval. The object store remains the source of truth.
The application reads objects; discovery, reindexing and disconnecting never create or delete
bucket objects. Source configuration, asset/index state and vectors persist in SQLite or the configured
PostgreSQL/pgvector database. Retrieved object bytes and model downloads are cached locally.

## Connect a source

1. Open **Connections**, select **MinIO · multimodal object store**, and enter a name, endpoint,
   existing bucket, access key and secret key. An optional prefix limits discovery to a folder.
2. Enable TLS for an HTTPS endpoint. Credentials need `s3:ListBucket`, `s3:GetBucketLocation` and
   `s3:GetObject` permissions; bucket creation, uploads and deletes are unnecessary.
3. Add the connection. CrossQuery verifies access and immediately queues a bucket sync.
4. Open **Multimodal → Sources & evidence** to browse object keys, inspect discovery/indexing
   status, or sync again. Future changes are discovered automatically, every 60 seconds by default.
5. Search by description, media type, claim number and connected source. A reference image can
   also be supplied as a query. Results link to the original source with page or timestamp evidence.

The MinIO connection appears beside PostgreSQL and MongoDB in **Connections**, where it can be
tested or disconnected. Disconnect removes its index records while preserving source objects.
Access and secret keys are never returned by connection-listing or source-status endpoints.

## Local setup

```bash
# From the repository root: original databases plus local MinIO, pgvector and Redis.
docker compose -f infra/docker-compose.yml --profile multimodal up -d --build
cd backend
uv sync --extra multimodal
uv run --extra multimodal uvicorn app.main:app --reload --port 8000
```

Install FFmpeg and ffprobe for audio/video decoding. Models are downloaded to ignored `data/models/`
on first use and inference runs locally on CPU. The dashboard runs with `cd frontend && npm ci &&
npm run dev -- --port 3001`. The local MinIO console is at `http://localhost:59001`.

For a ready-to-use local datastore, run the **dataset seeder**, which writes directly to local
MinIO independently of the application:

```bash
# From the repository root; the API must already be running for --connect.
PYTHONPATH=backend uv run --project backend --extra multimodal python dataset/generate_media.py \
  --include-audio --connect
```

This seeds `crossquery-media/crossquery-demo/` with a synthetic claim report, collision illustration,
scanned statement and video, plus a separate public speech reference. It creates a read-only demo
account and connects that existing data to CrossQuery. These are explicitly labeled demonstration
fixtures. Other applications or your existing pipelines can populate a source bucket normally;
CrossQuery discovers their objects without an ingestion/upload step in its dashboard.

## Discovery and indexing

The persistent `media_sources` table holds connection configuration, last sync/attempt times,
status and counts. Each asset references its source, original key, ETag/revision and metadata.
The `(source_id, object_key)` index makes repeated discovery idempotent. Identical object keys in
different stores remain independent.

A successful sync scans the configured prefix, stats supported objects, and queues new or changed
objects. Unchanged objects keep their existing index. Unsupported formats, empty objects and
objects over the configured size limit are skipped. Once the entire listing succeeds, index
records for disappeared or newly unsupported objects are removed. Failed or partial listings
never prune existing records. Object ETags, modification timestamps and entity metadata trigger
updates. Revision checks prevent an older indexing job from overwriting a newer object revision.

Source discovery runs separately from model inference. Indexing uses one CPU worker by default,
or Redis/RQ when configured. Index replacement and the ready transition are atomic. Failed jobs
retain their errors and can be reindexed; local startup resumes interrupted jobs and discovery.
Source failures back off until the next configured sync interval.

Claim association comes from source metadata (`x-amz-meta-claim-no`, or `x-amz-meta-entity-type`
and `x-amz-meta-entity-id`) or a `CL-YYYY-NNNNN` claim number in an object path. This supplies the
`claim_no` join key for existing PostgreSQL claim records.

| Module | Responsibility |
|---|---|
| `multimodal/source_models.py` | Validated MinIO/S3 connection settings |
| `multimodal/source_repository.py` | Source state, object identity and incremental discovery |
| `multimodal/sources.py` | Read-only connection tests, browsing and automatic bucket sync |
| `multimodal/storage.py` | Object retrieval and ETag-aware local cache |
| `multimodal/repository.py` | Persistent asset/job state and vectors; existing indexes migrate automatically |
| `multimodal/extraction.py` | Text chunks, PDF/DOCX, OCR, sampled video frames and audio |
| `multimodal/inference.py` | Lazy CPU CLIP, sentence embeddings, Whisper and OCR |
| `multimodal/service.py` | Source resolution, indexing lifecycle, search and rank fusion |
| `multimodal/worker.py` | Optional Redis/RQ indexing worker |
| `multimodal/connector.py` | Read-only semantic retrieval in the validated query DAG |
| `multimodal/evaluation.py` | Precision@k, recall@k, reciprocal rank and retrieval latency |
| `multimodal/routes.py` | Source connection, sync, browsing, streaming and search APIs |

## Retrieval and formats

Images and video frames use `sentence-transformers/clip-ViT-B-32`; documents, OCR text and
transcripts use `sentence-transformers/all-MiniLM-L6-v2`. Audio is transcribed with faster-whisper
`tiny.en` on CPU/int8. RapidOCR handles image text and scanned PDF pages. Changing an embedding
model requires reindexing.

Text queries are encoded into each applicable space; metadata filters apply before vector search.
Results are deduplicated by asset and fused using reciprocal rank fusion (constant 60). A displayed
cosine similarity describes the matched evidence and is not a probability. Image queries search
image/video-frame/scanned-page vectors. Audio retrieval searches speech transcripts; environmental
sound classification is outside this implementation.

Formats: PNG/JPEG/WebP/BMP; WAV/MP3/M4A/OGG/FLAC; MP4/WebM/MOV/MKV; TXT/Markdown/CSV/JSON/PDF/DOCX.
Defaults: 100 MB per object, 20 million pixels per image, 100 PDF pages, 500,000 characters per
chunking input, 600 seconds per recording/video and at most 32 sampled frames. Videos start at
frame time zero with a default five-second interval, increased for long clips to respect the cap.
Decoding depends on the installed FFmpeg codecs; browser playback depends on browser codecs.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/multimodal/sources` | List source connections with credentials redacted |
| POST | `/multimodal/sources` | Validate access, save a connection and queue discovery; 202 |
| POST | `/multimodal/sources/{id}/test` | Verify read access |
| POST | `/multimodal/sources/{id}/sync` | Queue incremental discovery; 202 |
| GET | `/multimodal/sources/{id}/objects?limit=100&after=...` | Browse object keys and index status |
| DELETE | `/multimodal/sources/{id}` | Disconnect and remove its index, retaining bucket objects |
| GET | `/multimodal/status` | Counts, adapters, supported formats and model names |
| GET | `/multimodal/assets?connected_only=true&source_id=...` | Discovered evidence and status |
| GET | `/multimodal/assets/{id}` | Asset/indexing status |
| GET | `/multimodal/assets/{id}/content` | Proxy the source object; HTTP range playback supported |
| POST | `/multimodal/assets/{id}/reindex` | Retry indexing an object |
| POST | `/multimodal/search` | Text retrieval, exact entity/modality/source filters |
| POST | `/multimodal/search/image` | Multipart reference-image query (`file`, `top_k`, optional `source_id`) |
| POST | `/multimodal/evaluation` | Evaluate labeled queries against relevant asset IDs |

```json
{
  "name": "minio:claim-evidence",
  "kind": "minio",
  "endpoint": "localhost:59000",
  "bucket": "existing-evidence",
  "prefix": "claims/",
  "access_key": "reader",
  "secret_key": "your-read-credential",
  "secure": false,
  "sync_interval_seconds": 60
}
```

Post the connection above to `/multimodal/sources`. Search with
`{"query":"rear-end collision damage","connected_only":true,"top_k":10,"entity_type":"claim",
"entity_id":"CL-2024-00001","source_id":"<optional-source-id>"}`. Bucket names/keys are source
metadata, and source byte access always resolves through the asset's own connection.

## Federated plans

The virtual catalog source remains `media:library/assets`. A `semantic_search` step accepts
`params.semantic` with the same text search fields, including optional source/entity filters.
Connected object stores feed that catalog automatically. The connector exposes claim numbers,
asset IDs, excerpts, source URIs, content links and timestamps/pages. Normal validated joins
combine those rows with PostgreSQL/MongoDB records; the fused answer includes a `media` evidence
list. The Ask screen renders that evidence, the Plan screen shows retrieval steps, and run results
persist across restarts. Federated media retrieval always uses connected-store evidence; disconnecting all sources leaves
no media results through that connector.

## Index/queue configuration

Connections are normally configured in the dashboard. Optional environment bootstrapping can
register the configured `MINIO_ENDPOINT`, `MINIO_BUCKET`, `MINIO_PREFIX`, credentials and TLS setting
when `MULTIMODAL_AUTO_CONNECT=true`; these settings must reference an existing bucket. No bucket
is created on connection. Connections saved by the dashboard resume sync automatically at startup.

SQLite and local cache work without an extra vector service. To use the Compose pgvector instance
and Redis worker instead:

```dotenv
MULTIMODAL_DATABASE_URL=postgresql+psycopg://crossquery:crossquery@localhost:55433/multimodal
MULTIMODAL_QUEUE=redis
MULTIMODAL_REDIS_URL=redis://localhost:56379/0
```

```bash
cd backend
uv run --extra multimodal rq worker crossquery-media --url redis://localhost:56379/0 \
  --worker-class rq.worker.SimpleWorker
```

Use the same environment/index database for the API and worker. PostgreSQL enables pgvector and
performs exact cosine ordering; SQLite does exact cosine ranking in Python. Approximate indexes
and large-library optimization remain future work. MinIO is built from a pinned upstream source
release because the old public container images are unavailable.

## Current contract and recorded verification

The dashboard's Connections tab combines PostgreSQL/MongoDB registration (`/connections`) with
MinIO source registration (`/multimodal/sources`). Source credentials persist in the media repository;
the query catalog uses the virtual `media:library/assets` interface. The API reports
`storage=object_stores` when sources are registered and `cache_storage=local` for cached object bytes.
Changing `MULTIMODAL_STORAGE` is unnecessary for dashboard source connections; that setting applies
to the older compatibility ingestion adapter.

An indexing job's states are `queued`, `indexing`, `ready` and `failed`. A source's discovery state
is separately `connected`, `syncing` or `failed`; completed discovery does not imply every queued
object has finished inference. The API permits sync intervals from 10 to 86,400 seconds, with 60
as the default. `source_id` in search is optional: omit it to query all connected sources, or use
an actual ID returned by `/multimodal/sources`.

The last implementation gate on **2026-10-23** passed **50 backend tests without skips** and
**6 browser tests**, plus frontend lint, TypeScript and production build. This is separate from
the earlier 22-question structured-query benchmark; media correctness/quality requires labeled
retrieval cases through `/multimodal/evaluation`.

## Verification

```bash
# Backend: models and optional infrastructure are real in the full gate.
RUN_MEDIA_MODELS=1 RUN_MEDIA_INFRA=1 HF_HUB_DISABLE_XET=1 uv run --project backend --extra multimodal pytest backend/tests
cd frontend
npm run lint
npx tsc --noEmit
npm run build
npm run test:e2e
```

Tests cover incremental discovery, object changes/removals, interrupted scans, revision races,
credential redaction, prefix/source isolation, schema migration and automatic background sync.
Real MinIO tests use a restricted read-only account, verify retrieval succeeds, and verify writes
are denied. Browser fixtures populate a temporary MinIO bucket independently, then test adding
that connection in the UI, object browsing, discovery of new objects, filtered search,
reference-image queries, missing-bucket errors, fused answers and mobile layout. Source fixture
buckets and test connections are cleaned up. Model tests also exercise actual text, image, OCR and
transcription inference; infrastructure tests cover pgvector and Redis. Webpack is selected for
local dev/build to avoid the host's Turbopack CSS-worker permission error.

Earlier direct upload APIs remain deprecated for compatibility; they are not used by the connected
source workflow or exposed as dashboard ingestion controls.

## Primary references

- [Sentence Transformers image search](https://sbert.net/examples/sentence_transformer/applications/image-search/README.html)
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
- [pgvector Python](https://github.com/pgvector/pgvector-python)
- [MinIO Python SDK](https://github.com/minio/minio-py)
- [RQ](https://python-rq.org/docs/)
- [Pinned MinIO release](https://github.com/minio/minio/releases/tag/RELEASE.2025-10-15T17-29-55Z)
