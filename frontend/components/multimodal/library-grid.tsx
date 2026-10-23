"use client";
import { useState, type Dispatch, type SetStateAction } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { mediaApi } from "@/lib/media-api";
import { message } from "@/lib/media-utils";
import type { MediaSearchResult } from "@/lib/media-types";
import { Loader2, RefreshCw, Trash2 } from "lucide-react";
import {
  assetAsEvidence,
  MediaPreview,
  modalityIcon,
} from "@/components/media-evidence";
import { Badge } from "@/components/ui/badge";
import { mediaUrl } from "@/lib/media-api";
import { size } from "@/lib/media-utils";
import type { MediaAsset } from "@/lib/media-types";
export function MediaLibraryGrid({
  assets,
  loading,
  refresh,
  setResult,
  setError,
}: {
  assets: MediaAsset[];
  loading: boolean;
  refresh: () => Promise<void>;
  setResult: Dispatch<SetStateAction<MediaSearchResult | null>>;
  setError: (message: string | null) => void;
}) {
  const [action, setAction] = useState<string | null>(null);
  const manage = async (asset: MediaAsset, remove: boolean) => {
    setAction(asset.id);
    setError(null);
    try {
      if (remove) {
        await mediaApi.remove(asset.id);
        setResult((current) =>
          current
            ? {
                ...current,
                hits: current.hits.filter((hit) => hit.asset.id !== asset.id),
              }
            : null,
        );
      } else await mediaApi.retry(asset.id);
      await refresh();
    } catch (err) {
      setError(message(err));
    } finally {
      setAction(null);
    }
  };
  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-display text-2xl text-ink">Your library</h2>
        <p className="text-xs text-stone">
          Showing the latest {assets.length} files · status updates
          automatically
        </p>
      </div>
      {assets.length ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {assets.map((asset) => {
            const Icon = modalityIcon(asset.modality);
            return (
              <Card key={asset.id} className="min-w-0 overflow-hidden">
                <MediaPreview item={assetAsEvidence(asset)} />
                <CardContent className="flex flex-col gap-3 pt-4">
                  <div className="flex items-center justify-between gap-2">
                    <Badge variant="outline">
                      <Icon className="mr-1 h-3 w-3" />
                      {asset.modality}
                    </Badge>
                    <Badge
                      variant={
                        asset.status === "ready"
                          ? "done"
                          : asset.status === "failed"
                            ? "failed"
                            : asset.status === "indexing"
                              ? "running"
                              : "pending"
                      }
                    >
                      {asset.status === "indexing" && (
                        <Loader2 className="mr-1 h-3 w-3 animate-spin" />
                      )}
                      {asset.status}
                    </Badge>
                  </div>
                  <h3
                    className="truncate text-sm font-medium text-ink"
                    title={asset.name}
                  >
                    {asset.name}
                  </h3>
                  <p className="text-xs text-stone">
                    {size(asset.size)} · {asset.part_count} indexed parts
                  </p>
                  {asset.entity_id && (
                    <p className="break-all font-mono text-xs text-primary">
                      {asset.entity_type}: {asset.entity_id}
                    </p>
                  )}
                  {asset.error && (
                    <p className="break-words rounded-md bg-failed/5 p-2 text-xs text-failed">
                      {asset.error}
                    </p>
                  )}
                  <div className="mt-auto flex items-center justify-between gap-2 border-t border-hairline-soft pt-3">
                    <a
                      href={mediaUrl(asset.content_url)}
                      target="_blank"
                      rel="noreferrer"
                      className="text-xs font-medium text-primary hover:underline"
                    >
                      Open source
                    </a>
                    <div className="flex gap-1">
                      <Button
                        variant="ghost"
                        size="icon"
                        aria-label={`Reindex ${asset.name}`}
                        disabled={
                          action === asset.id ||
                          asset.status === "queued" ||
                          asset.status === "indexing"
                        }
                        onClick={() => manage(asset, false)}
                      >
                        <RefreshCw className="h-3.5 w-3.5" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon"
                        aria-label={`Delete ${asset.name}`}
                        disabled={
                          action === asset.id || asset.status === "indexing"
                        }
                        onClick={() => manage(asset, true)}
                      >
                        {action === asset.id ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Trash2 className="h-3.5 w-3.5" />
                        )}
                      </Button>
                    </div>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      ) : (
        <p className="rounded-lg border border-hairline-soft px-6 py-10 text-center text-sm text-steel">
          {loading
            ? "Loading your library…"
            : "No evidence yet. Upload files above to get started."}
        </p>
      )}
    </section>
  );
}
