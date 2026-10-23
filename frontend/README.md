# CrossQuery dashboard

Next.js App Router + React + TypeScript, styled with Tailwind and the cream/orange design tokens
in [DESIGN.md](../DESIGN.md). Display/UI/code fonts are Fraunces, Inter and JetBrains Mono.
React Flow renders plans, Monaco shows queries and Recharts displays evaluation results.

## Run locally

Start the backend and stores using [the project setup](../README.md#local-setup), then run:

```bash
# From frontend/
npm ci
npm run dev -- --port 3001
```

Open [http://localhost:3001](http://localhost:3001). Requests go directly to the FastAPI backend,
defaulting to `http://localhost:8000`; override `NEXT_PUBLIC_API_BASE_URL` in `.env.local` before
starting/building if necessary. The API's `CORS_ORIGINS` must include the dashboard origin.

Both local dev and production builds explicitly use Webpack because Turbopack's CSS worker fails
with a permission error on the current host.

## Routes and workflow

| Route | Screen |
|---|---|
| `/` | Ask: prompt, live execution, metrics, attributed table and supporting media |
| `/multimodal` | Search evidence; inspect connected buckets, browse objects and sync discovered evidence |
| `/plan` | DAG, per-step query explanations and raw `plan.v1` |
| `/catalog` | Database schema, virtual media catalog and candidate links |
| `/connections` | PostgreSQL, MongoDB and MinIO connection forms and connectivity controls |
| `/evaluation` | Structured-query evaluation charts and persisted run history |

For media, select **MinIO · multimodal object store** in Connections and provide the endpoint,
existing bucket, read credentials, optional prefix and TLS setting. Discovery starts immediately;
automatic sync defaults to one minute. The **Sources & evidence** tab shows source status,
object keys and indexing progress. Search supports text, a reference image, media type, source
and claim filters. Source links and timestamp/page references accompany matching evidence.

The bucket remains the source of truth. The dashboard uses connection/discovery controls rather
than a file-upload ingestion form. Disconnecting a source removes its index and preserves bucket
objects. See [the source and model guide](../docs/multimodal.md) for setup and behavior.

## Module map

| Path | Responsibility |
|---|---|
| `app/multimodal/page.tsx` | Media screen state, polling, result rendering and tabs |
| `app/connections/page.tsx` | Structured-source and MinIO connection management |
| `components/multimodal/search-panel.tsx` | Text/reference-image queries and filters |
| `components/multimodal/sources-panel.tsx` | Source browsing and synchronization controls |
| `components/multimodal/library-grid.tsx` | Discovered objects, indexing status and reindex actions |
| `components/media-evidence.tsx` | Shared image/audio/video/document previews and source attribution |
| `lib/media-api.ts` / `lib/media-types.ts` | Typed source/discovery/retrieval client and payloads |
| `lib/api.ts` / `lib/use-query-run.ts` | Shared REST client and SSE query lifecycle |
| `tests/multimodal.spec.ts` | Browser coverage for the connected-store workflow |
| `tests/fixtures/object_store.py` | Independent temporary MinIO fixture seeding and cleanup |

## Checks and production

```bash
npm run lint
npx tsc --noEmit
npm run build
npm run start -- --port 3001
```

Google Fonts are fetched by `next/font` during a clean build; the build needs access to those
configured font resources. Source media is served by the backend, including range requests for
recording/video playback.

## Browser tests

Start the local Compose profile and seed the structured demo as described in the root README.
The browser fixtures use the local MinIO service on port 59000 with its Compose demo credentials.

```bash
npx playwright install chromium
npm run test:e2e
```

Playwright starts or reuses the API on 8000 and dashboard on 3001. The six browser cases cover
MinIO registration and object browsing, discovery of new bucket objects, filtered/reference-image
retrieval, missing-bucket errors, source-attributed SSE answers and mobile overflow. Fixtures write
to their own temporary MinIO bucket directly, and remove test connections/bucket contents afterward.
The SSE rendering case supplies a controlled query response; the source/search cases use the API
and local models. Artifacts are saved to ignored `test-results/`.

The last implementation verification on 2026-10-23 passed all six browser cases plus lint,
TypeScript and the production build. See [the backend verification instructions](../README.md#verification)
for the full 50-test backend gate and model/infrastructure prerequisites.
