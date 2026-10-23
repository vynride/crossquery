import { API_BASE, request } from "./api";
import type {
  MediaAsset,
  MediaSearch,
  MediaSearchResult,
  MediaStatus,
} from "./media-types";

export const mediaUrl = (path: string) => `${API_BASE}${path}`;
export const mediaApi = {
  status: () => request<MediaStatus>("/multimodal/status"),
  library: () =>
    request<{ assets: MediaAsset[]; counts: Record<string, number> }>(
      "/multimodal/assets",
    ),
  upload: (file: File, entityType: string, entityId: string) => {
    const body = new FormData();
    body.set("file", file);
    if (entityId.trim()) {
      body.set("entity_type", entityType.trim() || "claim");
      body.set("entity_id", entityId.trim());
    }
    return request<MediaAsset>("/multimodal/assets", { method: "POST", body });
  },
  search: (body: MediaSearch) =>
    request<MediaSearchResult>("/multimodal/search", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  searchImage: (file: File, topK: number) => {
    const body = new FormData();
    body.set("file", file);
    body.set("top_k", String(topK));
    return request<MediaSearchResult>("/multimodal/search/image", {
      method: "POST",
      body,
    });
  },
  retry: (id: string) =>
    request<MediaAsset>(`/multimodal/assets/${id}/reindex`, { method: "POST" }),
  remove: (id: string) =>
    request<{ deleted: boolean }>(`/multimodal/assets/${id}`, {
      method: "DELETE",
    }),
  importObject: (objectKey: string, entityType: string, entityId: string) =>
    request<MediaAsset>("/multimodal/import", {
      method: "POST",
      body: JSON.stringify({
        object_key: objectKey,
        entity_type: entityType || null,
        entity_id: entityId || null,
      }),
    }),
};
