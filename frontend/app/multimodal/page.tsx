"use client";
import { FileSearch, RefreshCw, Upload, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  assetAsEvidence,
  MediaEvidenceGrid,
} from "@/components/media-evidence";
import { MediaSearchPanel } from "@/components/multimodal/search-panel";
import { MediaUploadPanel } from "@/components/multimodal/upload-panel";
import { MediaLibraryGrid } from "@/components/multimodal/library-grid";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { mediaApi } from "@/lib/media-api";
import { message } from "@/lib/media-utils";
import type {
  MediaAsset,
  MediaSearchResult,
  MediaStatus,
} from "@/lib/media-types";
import { cn } from "@/lib/utils";
export default function MultimodalPage() {
  const [tab, setTab] = useState<"search" | "library">("search");
  const [status, setStatus] = useState<MediaStatus | null>(null);
  const [assets, setAssets] = useState<MediaAsset[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [result, setResult] = useState<MediaSearchResult | null>(null);
  const alive = useRef(false);
  const refresh = useCallback(async () => {
    try {
      const [state, library] = await Promise.all([
        mediaApi.status(),
        mediaApi.library(),
      ]);
      if (alive.current) {
        setStatus(state);
        setAssets(library.assets);
      }
    } catch (err) {
      if (alive.current) setError(message(err));
    } finally {
      if (alive.current) setLoading(false);
    }
  }, []);
  useEffect(() => {
    alive.current = true;
    void refresh();
    const timer = setInterval(() => {
      void refresh();
    }, 2500);
    return () => {
      alive.current = false;
      clearInterval(timer);
    };
  }, [refresh]);

  const counts = status?.counts ?? {};
  const ready = counts.ready ?? 0;
  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[1px] text-primary">
            Multimodal library
          </p>
          <h1 className="mt-2 font-display text-4xl leading-tight text-ink">
            Find the evidence behind the answer.
          </h1>
          <p className="mt-3 max-w-2xl text-slate">
            Search photographs, recordings, videos and documents by meaning.
            Keep every match connected to its source and claim.
          </p>
        </div>
        <Badge variant="cream" className="mt-1">
          Local inference
        </Badge>
      </section>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          ["Ready to search", ready],
          ["Indexing", counts.indexing ?? 0],
          ["Queued", counts.queued ?? 0],
          ["Needs attention", counts.failed ?? 0],
        ].map(([label, value]) => (
          <Card key={label}>
            <CardContent className="pt-4">
              <p className="text-xs text-stone">{label}</p>
              <p className="mt-1 font-display text-2xl text-ink">
                {loading ? "—" : value}
              </p>
            </CardContent>
          </Card>
        ))}
      </div>

      <div className="flex items-center justify-between border-b border-hairline">
        <div
          className="flex gap-1"
          role="tablist"
          aria-label="Multimodal services"
        >
          {(
            [
              ["search", "Search evidence"],
              ["library", "Manage library"],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              role="tab"
              aria-selected={tab === value}
              onClick={() => {
                setTab(value);
                setError(null);
              }}
              className={cn(
                "-mb-px border-b-2 px-4 py-3 text-sm font-medium",
                tab === value
                  ? "border-primary text-primary"
                  : "border-transparent text-steel hover:text-ink",
              )}
            >
              {label}
            </button>
          ))}
        </div>
        <Button
          variant="ghost"
          size="icon"
          aria-label="Refresh library"
          onClick={() => {
            setError(null);
            void refresh();
          }}
        >
          <RefreshCw className="h-4 w-4" />
        </Button>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-md border border-failed/30 bg-failed/5 px-4 py-3 text-sm text-failed"
        >
          {error}
        </div>
      )}
      {notice && (
        <div
          role="status"
          className="flex items-center justify-between gap-3 rounded-md border border-beige-deep bg-cream-light px-4 py-3 text-sm text-charcoal"
        >
          {notice}
          <button aria-label="Dismiss notice" onClick={() => setNotice(null)}>
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      <div hidden={tab !== "search"}>
        <div className="flex flex-col gap-6">
          <MediaSearchPanel
            ready={ready}
            setResult={setResult}
            setError={setError}
          />
          {result ? (
            <section aria-live="polite" className="flex flex-col gap-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="font-display text-2xl text-ink">
                  Matching evidence
                </h2>
                <p className="text-xs text-stone">
                  {result.hits.length} matches · {result.elapsed_ms.toFixed(0)}{" "}
                  ms
                </p>
              </div>
              {result.hits.length ? (
                <MediaEvidenceGrid
                  items={result.hits.map((hit) => ({
                    ...assetAsEvidence(hit.asset),
                    ...hit,
                  }))}
                />
              ) : (
                <p className="rounded-lg border border-hairline-soft px-6 py-10 text-center text-sm text-steel">
                  No evidence matched these filters. Try a broader description
                  or another claim number.
                </p>
              )}
            </section>
          ) : (
            <Card>
              <CardContent className="flex flex-col items-center gap-3 py-12 text-center">
                <FileSearch
                  className="h-9 w-9 text-primary"
                  strokeWidth={1.4}
                />
                <h2 className="font-display text-2xl text-ink">
                  {ready
                    ? "A description is all you need."
                    : "Build your evidence library."}
                </h2>
                <p className="max-w-lg text-sm text-steel">
                  {ready
                    ? "Describe a scene, a statement or a document to find relevant evidence across your library."
                    : "Add images, audio, videos or documents, then search them together. The first upload may take longer while local models are prepared."}
                </p>
                {!ready && (
                  <Button variant="cream" onClick={() => setTab("library")}>
                    <Upload className="h-4 w-4" />
                    Add evidence
                  </Button>
                )}
              </CardContent>
            </Card>
          )}
        </div>
      </div>
      <div hidden={tab !== "library"}>
        <div className="flex flex-col gap-6">
          <MediaUploadPanel
            status={status}
            refresh={refresh}
            setError={setError}
            setNotice={setNotice}
          />
          <MediaLibraryGrid
            assets={assets}
            loading={loading}
            refresh={refresh}
            setResult={setResult}
            setError={setError}
          />
        </div>
      </div>
    </div>
  );
}
