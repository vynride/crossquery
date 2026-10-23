export type Modality = "image" | "audio" | "video" | "document";
export type MediaAsset = {
  id: string;
  source_id: string | null;
  name: string;
  modality: Modality;
  mime_type: string;
  source: string;
  size: number;
  entity_type: string | null;
  entity_id: string | null;
  status: "queued" | "indexing" | "ready" | "failed";
  error: string | null;
  part_count: number;
  created_at: string;
  content_url: string;
};
export type MediaSearch = {
  source_id?: string | null;
  connected_only?: boolean;
  query: string;
  top_k?: number;
  modalities?: Modality[];
  entity_type?: string | null;
  entity_id?: string | null;
  min_score?: number;
};
export type MediaEvidence = {
  asset_id: string;
  name: string;
  modality: Modality;
  content_url: string;
  source: string;
  excerpt: string;
  score: number;
  start: number | null;
  end: number | null;
  page: number | null;
  entity_type?: string | null;
  entity_id?: string | null;
};
export type MediaHit = Omit<
  MediaEvidence,
  "asset_id" | "name" | "modality" | "content_url" | "source"
> & {
  asset: MediaAsset;
  rank_score: number;
  evidence: Pick<
    MediaEvidence,
    "excerpt" | "score" | "start" | "end" | "page"
  >[];
};
export type MediaSearchResult = {
  query: string;
  hits: MediaHit[];
  elapsed_ms: number;
};
export type MediaStatus = {
  source_count: number;
  counts: Record<string, number>;
  storage: string;
  queue: string;
  vector_backend: string;
  formats: string[];
  max_upload_mb: number;
  models: { text: string; image: string; audio: string };
};

export type MediaSource = {
  id: string;
  name: string;
  kind: "minio" | "s3";
  endpoint: string;
  bucket: string;
  prefix: string;
  secure: boolean;
  sync_interval_seconds: number;
  status: "connected" | "syncing" | "failed";
  error: string | null;
  last_sync: string | null;
  summary: Record<string, number>;
};
export type SourceConnection = {
  name: string;
  endpoint: string;
  access_key: string;
  secret_key: string;
  bucket: string;
  prefix: string;
  secure: boolean;
  sync_interval_seconds: number;
};
export type SourceObject = {
  key: string;
  size: number;
  supported: boolean;
  status: string;
  asset_id: string | null;
};
export type SourceObjects = {
  objects: SourceObject[];
  next_after: string | null;
};
