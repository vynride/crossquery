"use client";

import { ExternalLink, FileText, Film, ImageIcon, Mic } from "lucide-react";
import Image from "next/image";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { mediaUrl } from "@/lib/media-api";
import type { MediaAsset, MediaEvidence, Modality } from "@/lib/media-types";

const ICONS = { image: ImageIcon, audio: Mic, video: Film, document: FileText };
export function timestamp(seconds: number) {
  return `${Math.floor(seconds / 60)}:${Math.floor(seconds % 60)
    .toString()
    .padStart(2, "0")}`;
}

export function MediaPreview({
  item,
}: {
  item: Pick<MediaEvidence, "content_url" | "modality" | "name" | "start">;
}) {
  const url = mediaUrl(item.content_url);
  if (item.modality === "image") {
    return (
      <Image
        src={url}
        alt={item.name}
        width={640}
        height={400}
        unoptimized
        className="h-48 w-full rounded-t-lg bg-surface object-contain"
      />
    );
  }
  if (item.modality === "video") {
    return (
      <video
        controls
        preload="metadata"
        aria-label={item.name}
        src={`${url}#t=${item.start ?? 0}`}
        className="h-48 w-full rounded-t-lg bg-ink object-contain"
      />
    );
  }
  if (item.modality === "audio") {
    return (
      <div className="flex h-32 items-center rounded-t-lg bg-cream-light px-5">
        <audio
          controls
          preload="none"
          aria-label={item.name}
          src={`${url}#t=${item.start ?? 0}`}
          className="w-full"
        />
      </div>
    );
  }
  return (
    <div className="flex h-28 items-center justify-center gap-3 rounded-t-lg bg-cream-light text-steel">
      <FileText className="h-8 w-8 text-primary" strokeWidth={1.5} />
      <span className="font-display text-xl">Document evidence</span>
    </div>
  );
}

export function MediaEvidenceGrid({ items }: { items: MediaEvidence[] }) {
  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
      {items
        .filter((item) => item.content_url && item.asset_id)
        .map((item) => {
          const Icon = ICONS[item.modality] ?? FileText;
          const anchor = item.page
            ? `#page=${item.page}`
            : item.start != null
              ? `#t=${item.start}`
              : "";
          return (
            <Card key={item.asset_id} className="min-w-0 overflow-hidden">
              <MediaPreview item={item} />
              <CardContent className="flex flex-col gap-3 pt-4">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="cream">
                    <Icon className="mr-1 h-3 w-3" />
                    {item.modality}
                  </Badge>
                  {item.page && (
                    <span className="text-xs text-stone">Page {item.page}</span>
                  )}
                  {item.start != null && (
                    <span className="text-xs text-stone">
                      {timestamp(item.start)}
                      {item.end != null ? `–${timestamp(item.end)}` : ""}
                    </span>
                  )}
                </div>
                <h3
                  className="truncate text-sm font-medium text-ink"
                  title={item.name}
                >
                  {item.name}
                </h3>
                {item.entity_id && (
                  <p className="font-mono text-xs text-primary">
                    {item.entity_type ?? "Entity"}: {item.entity_id}
                  </p>
                )}
                <p className="line-clamp-4 whitespace-pre-wrap text-sm leading-relaxed text-slate">
                  {item.excerpt ||
                    (item.modality === "video"
                      ? "A matching frame from this video."
                      : "A visual match from your library.")}
                </p>
                <p
                  className="text-xs text-stone"
                  title="Cosine similarity of the matching evidence; this is not a probability."
                >
                  Similarity {item.score.toFixed(3)}
                </p>
                <div className="mt-auto border-t border-hairline-soft pt-3">
                  <p className="mb-2 break-all font-mono text-[10px] text-stone">
                    {item.source}
                  </p>
                  <a
                    href={`${mediaUrl(item.content_url)}${anchor}`}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
                  >
                    Open source <ExternalLink className="h-3 w-3" />
                  </a>
                </div>
              </CardContent>
            </Card>
          );
        })}
    </div>
  );
}

export function assetAsEvidence(asset: MediaAsset): MediaEvidence {
  return {
    asset_id: asset.id,
    name: asset.name,
    modality: asset.modality,
    content_url: asset.content_url,
    source: asset.source,
    excerpt: "",
    score: 0,
    start: null,
    end: null,
    page: null,
    entity_type: asset.entity_type,
    entity_id: asset.entity_id,
  };
}
export const modalityIcon = (kind: Modality) => ICONS[kind];
