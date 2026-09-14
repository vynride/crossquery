# Cross-Database Query Engine

Natural-language querying across heterogeneous stores. The LLM compiles a plain-English
question into a validated, read-only, structured execution plan; a deterministic engine
executes it across the connected databases and fuses the results into one source-attributed
answer.

> **Current scope (MVP):** PostgreSQL + MongoDB, structured/text data only.
> Oracle, MinIO, embeddings and multimodal (image/audio/video) retrieval are planned for
> later versions. See `synopsis.md` for the full project vision.

## Repository layout

```
backend/    FastAPI service: connectors, catalog, planner, executor, API
frontend/   Next.js dashboard (App Router, Tailwind, shadcn/ui)
infra/      Docker Compose and container config
dataset/    Synthetic dataset generator and ground-truth query suite
docs/       Design notes and plan specification
```

## Quick start

1. Copy `.env.example` to `.env` and fill in your LLM key.
2. Start the stores: `docker compose -f infra/docker-compose.yml up -d`
3. Backend: `cd backend && uv sync && uv run uvicorn app.main:app --reload`
4. Frontend: `cd frontend && npm install && npm run dev`
