"use client";
import Link from "next/link";
import { Database, FolderSearch, Loader2, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { mediaApi, mediaUrl } from "@/lib/media-api";
import type { MediaSource, SourceObjects } from "@/lib/media-types";
import { message, size } from "@/lib/media-utils";

export function MediaSourcesPanel({
  sources,
  refresh,
  setError,
}: {
  sources: MediaSource[];
  refresh: () => Promise<void>;
  setError: (error: string | null) => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [opened, setOpened] = useState<string | null>(null);
  const [listing, setListing] = useState<SourceObjects | null>(null);
  const sync = async (source: MediaSource) => {
    setBusy(source.id);
    setError(null);
    try {
      await mediaApi.syncSource(source.id);
      await refresh();
    } catch (error) {
      setError(message(error));
    } finally {
      setBusy(null);
    }
  };
  const browse = async (id: string, after?: string) => {
    setBusy(id);
    setError(null);
    try {
      const result = await mediaApi.sourceObjects(id, after);
      setOpened(id);
      setListing((previous) =>
        after && previous
          ? { ...result, objects: [...previous.objects, ...result.objects] }
          : result,
      );
    } catch (error) {
      setError(message(error));
    } finally {
      setBusy(null);
    }
  };
  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-display text-2xl text-ink">
            Connected object stores
          </h2>
          <p className="mt-1 text-sm text-steel">
            Existing bucket objects are discovered and indexed automatically.
          </p>
        </div>
        <Link
          href="/connections"
          className="text-sm font-medium text-primary hover:underline"
        >
          Manage connections →
        </Link>
      </div>
      {!sources.length && (
        <Card variant="cream">
          <CardContent className="flex flex-col items-start gap-3 pt-5">
            <Database className="h-7 w-7 text-primary" />
            <h3 className="font-medium">Connect your MinIO bucket</h3>
            <p className="text-sm text-steel">
              Provide its endpoint, bucket and read credentials in Connections.
              CrossQuery reads the objects already stored there.
            </p>
            <Link
              href="/connections"
              className="text-sm font-medium text-primary hover:underline"
            >
              Add an object store →
            </Link>
          </CardContent>
        </Card>
      )}
      {sources.map((source) => (
        <Card key={source.id} variant="cream">
          <CardContent className="flex flex-col gap-3 pt-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <Database className="h-4 w-4 text-primary" />
                <h3 className="font-medium text-ink">{source.name}</h3>
                <Badge
                  variant={
                    source.status === "connected"
                      ? "done"
                      : source.status === "syncing"
                        ? "running"
                        : "failed"
                  }
                >
                  {source.status}
                </Badge>
              </div>
              <div className="flex gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={busy === source.id}
                  aria-label={`Browse ${source.name}`}
                  onClick={() => browse(source.id)}
                >
                  <FolderSearch className="h-4 w-4" />
                  Browse objects
                </Button>
                <Button
                  size="sm"
                  disabled={busy === source.id || source.status === "syncing"}
                  aria-label={`Sync ${source.name}`}
                  onClick={() => sync(source)}
                >
                  {source.status === "syncing" ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <RefreshCw className="h-4 w-4" />
                  )}
                  Sync bucket
                </Button>
              </div>
            </div>
            <p className="break-all font-mono text-xs text-steel">
              {source.kind}://{source.endpoint}/{source.bucket}/{source.prefix}
            </p>
            <p className="text-xs text-steel">
              {source.summary.discovered ?? 0} objects discovered ·{" "}
              {source.summary.skipped ?? 0} skipped · auto sync every{" "}
              {source.sync_interval_seconds}s
            </p>
            <p className="text-xs text-stone">
              Last sync:{" "}
              {source.last_sync
                ? new Date(source.last_sync).toLocaleString()
                : "Not yet completed"}
            </p>
            {source.error && (
              <p className="rounded-md bg-failed/5 p-3 text-xs text-failed">
                {source.error}
              </p>
            )}
            {opened === source.id && listing && (
              <div className="overflow-auto rounded-md border border-beige-deep bg-canvas">
                <table className="w-full text-left text-xs">
                  <thead className="bg-cream-light">
                    <tr>
                      <th className="px-3 py-2">Object key</th>
                      <th className="px-3 py-2">Size</th>
                      <th className="px-3 py-2">Index status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {listing.objects.map((object) => (
                      <tr
                        key={object.key}
                        className="border-t border-hairline-soft"
                      >
                        <td className="max-w-lg break-all px-3 py-2 font-mono">
                          {object.asset_id ? (
                            <a
                              href={mediaUrl(
                                `/multimodal/assets/${object.asset_id}/content`,
                              )}
                              target="_blank"
                              rel="noreferrer"
                              className="text-primary hover:underline"
                            >
                              {object.key}
                            </a>
                          ) : (
                            object.key
                          )}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2 text-steel">
                          {size(object.size)}
                        </td>
                        <td className="px-3 py-2 text-steel">
                          {object.status}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {!listing.objects.length && (
                  <p className="px-3 py-4 text-steel">
                    No objects in this prefix.
                  </p>
                )}
                {listing.next_after && (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() =>
                      browse(source.id, listing.next_after ?? undefined)
                    }
                  >
                    Load more
                  </Button>
                )}
              </div>
            )}
          </CardContent>
        </Card>
      ))}
    </section>
  );
}
