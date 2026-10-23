export type Modality = "image" | "audio" | "video" | "document";
export type MediaAsset = {
  id: string;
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
  counts: Record<string, number>;
  storage: string;
  queue: string;
  vector_backend: string;
  formats: string[];
  max_upload_mb: number;
  models: { text: string; image: string; audio: string };
};
