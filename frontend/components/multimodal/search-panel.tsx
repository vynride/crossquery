"use client";
import { useState, type Dispatch, type SetStateAction } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { mediaApi } from "@/lib/media-api";
import { message } from "@/lib/media-utils";
import type { MediaSearchResult, MediaSource } from "@/lib/media-types";
import { Loader2, Search } from "lucide-react";
import { Input } from "@/components/ui/input";
import type { Modality } from "@/lib/media-types";
const selectClass =
  "h-11 rounded-md border border-hairline-strong bg-canvas px-3 text-sm text-ink focus:outline-primary";
export function MediaSearchPanel({
  ready,
  setResult,
  setError,
  sources,
}: {
  ready: number;
  sources: MediaSource[];
  setResult: Dispatch<SetStateAction<MediaSearchResult | null>>;
  setError: (message: string | null) => void;
}) {
  const [sourceId, setSourceId] = useState("");
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<"text" | "image">("text");
  const [queryImage, setQueryImage] = useState<File | null>(null);
  const [modality, setModality] = useState<Modality | "">("");
  const [claim, setClaim] = useState("");
  const [topK, setTopK] = useState(10);
  const [searching, setSearching] = useState(false);
  const search = async (event: React.FormEvent) => {
    event.preventDefault();
    setSearching(true);
    setError(null);
    setResult(null);
    try {
      const found =
        mode === "image" && queryImage
          ? await mediaApi.searchImage(queryImage, topK, sourceId)
          : await mediaApi.search({
              source_id: sourceId || null,
              query: query.trim(),
              top_k: topK,
              modalities: modality ? [modality] : [],
              entity_type: claim.trim() ? "claim" : null,
              entity_id: claim.trim() || null,
            });
      setResult(found);
    } catch (err) {
      setError(message(err));
    } finally {
      setSearching(false);
    }
  };
  return (
    <Card variant="cream">
      <CardContent className="pt-6">
        <form onSubmit={search} className="flex flex-col gap-4">
          <div className="flex gap-3 text-xs">
            <button
              type="button"
              onClick={() => setMode("text")}
              aria-pressed={mode === "text"}
              className={
                mode === "text" ? "font-semibold text-primary" : "text-steel"
              }
            >
              Describe the evidence
            </button>
            <span className="text-beige-deep">|</span>
            <button
              type="button"
              onClick={() => setMode("image")}
              aria-pressed={mode === "image"}
              className={
                mode === "image" ? "font-semibold text-primary" : "text-steel"
              }
            >
              Use a reference image
            </button>
          </div>
          {mode === "text" ? (
            <Input
              aria-label="Search evidence"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="e.g. vehicle damage after a rear-end collision"
            />
          ) : (
            <label className="text-sm text-steel">
              Reference image{" "}
              <input
                aria-label="Reference image"
                type="file"
                accept="image/png,image/jpeg,image/webp"
                className="mt-2 block w-full text-sm"
                onChange={(event) =>
                  setQueryImage(event.target.files?.[0] ?? null)
                }
              />
            </label>
          )}
          <div className="grid gap-3 sm:grid-cols-[1fr_1.5fr_100px_auto]">
            {mode === "text" ? (
              <>
                <select
                  aria-label="Media type"
                  className={selectClass}
                  value={modality}
                  onChange={(event) =>
                    setModality(event.target.value as Modality | "")
                  }
                >
                  <option value="">All media</option>
                  <option value="image">Images</option>
                  <option value="audio">Audio</option>
                  <option value="video">Video</option>
                  <option value="document">Documents</option>
                </select>
                <Input
                  aria-label="Filter by claim"
                  placeholder="Claim number (optional)"
                  value={claim}
                  onChange={(event) => setClaim(event.target.value)}
                />
              </>
            ) : (
              <p className="self-center text-xs text-steel sm:col-span-2">
                Find similar images and matching video or document frames.
              </p>
            )}
            <select
              aria-label="Number of results"
              className={selectClass}
              value={topK}
              onChange={(event) => setTopK(Number(event.target.value))}
            >
              <option value={5}>Top 5</option>
              <option value={10}>Top 10</option>
              <option value={20}>Top 20</option>
            </select>
            <Button
              type="submit"
              className="h-11"
              disabled={
                searching ||
                ready === 0 ||
                (mode === "text" ? !query.trim() : !queryImage)
              }
            >
              {searching ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Search className="h-4 w-4" />
              )}
              {searching ? "Searching" : "Search"}
            </Button>
          </div>
          <select
            aria-label="Search source"
            className={selectClass}
            value={sourceId}
            onChange={(event) => setSourceId(event.target.value)}
          >
            <option value="">All connected sources</option>
            {sources.map((source) => (
              <option key={source.id} value={source.id}>
                {source.name} · {source.bucket}
              </option>
            ))}
          </select>
          <p className="text-xs text-steel">
            Matches include their source, document page or recording timestamp.
            Speech is searched through its transcript.
          </p>
        </form>
      </CardContent>
    </Card>
  );
}
