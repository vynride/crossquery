"use client";
import { useRef, useState } from "react";
import { Upload, Loader2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { mediaApi } from "@/lib/media-api";
import { message, size } from "@/lib/media-utils";
import type { MediaStatus } from "@/lib/media-types";
import { cn } from "@/lib/utils";
export function MediaUploadPanel({
  status,
  refresh,
  setError,
  setNotice,
}: {
  status: MediaStatus | null;
  refresh: () => Promise<void>;
  setError: (message: string | null) => void;
  setNotice: (message: string | null) => void;
}) {
  const [files, setFiles] = useState<File[]>([]);
  const [entityType, setEntityType] = useState("claim");
  const [entityId, setEntityId] = useState("");
  const [objectKey, setObjectKey] = useState("");
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const upload = async (event: React.FormEvent) => {
    event.preventDefault();
    setUploading(true);
    setError(null);
    setNotice(null);
    const failed: File[] = [];
    let uploaded = 0;
    for (const file of files) {
      try {
        if (status && file.size > status.max_upload_mb * 1024 * 1024)
          throw new Error(`${file.name} exceeds ${status.max_upload_mb} MB`);
        const asset = await mediaApi.upload(file, entityType, entityId);
        if (asset.status === "failed")
          throw new Error(asset.error || "Could not queue indexing");
        uploaded++;
      } catch (err) {
        failed.push(file);
        setError(message(err));
      }
    }
    setFiles(failed);
    setUploading(false);
    if (fileInput.current) fileInput.current.value = "";
    if (uploaded)
      setNotice(
        `${uploaded} file${uploaded === 1 ? "" : "s"} added. Indexing continues in the background.`,
      );
    await refresh();
  };
  const importObject = async () => {
    setUploading(true);
    setError(null);
    try {
      const asset = await mediaApi.importObject(
        objectKey.trim(),
        entityType,
        entityId,
      );
      if (asset.status === "failed")
        throw new Error(asset.error || "Could not queue indexing");
      setObjectKey("");
      setNotice("Object added to the indexing queue.");
      await refresh();
    } catch (err) {
      setError(message(err));
    } finally {
      setUploading(false);
    }
  };
  return (
    <Card variant="cream">
      <CardHeader>
        <CardTitle>Add evidence</CardTitle>
        <CardDescription>
          Files are indexed in the background. Associate an entity to join
          evidence with database records.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={upload} className="flex flex-col gap-4">
          <div
            onDragOver={(event) => {
              event.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              if (!uploading) setFiles(Array.from(event.dataTransfer.files));
            }}
            className={cn(
              "rounded-lg border border-dashed px-5 py-6",
              dragging
                ? "border-primary bg-cream-deeper"
                : "border-beige-deep bg-canvas",
            )}
          >
            <label className="flex flex-col gap-2 text-sm text-ink">
              <span className="flex items-center gap-2 font-medium">
                <Upload className="h-4 w-4 text-primary" />
                Drop files here or choose from your device
              </span>
              <input
                ref={fileInput}
                type="file"
                aria-label="Evidence files"
                multiple
                accept={status?.formats.join(",")}
                disabled={uploading}
                onChange={(event) =>
                  setFiles(Array.from(event.target.files ?? []))
                }
                className="block w-full cursor-pointer text-sm text-steel file:mr-4 file:rounded-md file:border-0 file:bg-cream file:px-4 file:py-2 file:text-sm file:text-ink"
              />
            </label>
            <p className="mt-3 text-xs text-stone">
              Images, audio, video, PDF, DOCX and text · up to{" "}
              {status?.max_upload_mb ?? 100} MB per file
            </p>
          </div>
          {files.length > 0 && (
            <ul className="flex flex-col gap-1">
              {files.map((file, index) => (
                <li
                  key={`${file.name}-${index}`}
                  className="flex items-center justify-between gap-2 text-xs text-steel"
                >
                  <span className="truncate">
                    {file.name} · {size(file.size)}
                  </span>
                  <button
                    type="button"
                    disabled={uploading}
                    aria-label={`Remove ${file.name}`}
                    onClick={() =>
                      setFiles((current) =>
                        current.filter((_, position) => position !== index),
                      )
                    }
                  >
                    <X className="h-3 w-3" />
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="grid gap-3 sm:grid-cols-[150px_1fr_auto]">
            <Input
              aria-label="Entity type"
              value={entityType}
              onChange={(event) => setEntityType(event.target.value)}
              placeholder="Entity type"
            />
            <Input
              aria-label="Entity ID"
              value={entityId}
              onChange={(event) => setEntityId(event.target.value)}
              placeholder="Entity ID, e.g. CL-2024-00001 (optional)"
            />
            <Button type="submit" disabled={uploading || files.length === 0}>
              {uploading ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Upload className="h-4 w-4" />
              )}
              {uploading ? "Adding files" : "Upload and index"}
            </Button>
          </div>
        </form>
        {status?.storage === "minio" && (
          <div className="mt-5 flex flex-col gap-3 border-t border-beige-deep pt-4 sm:flex-row">
            <Input
              aria-label="MinIO object key"
              value={objectKey}
              onChange={(event) => setObjectKey(event.target.value)}
              placeholder="Existing bucket object key, e.g. claims/photo.jpg"
            />
            <Button
              variant="secondary"
              disabled={uploading || !objectKey.trim()}
              onClick={importObject}
            >
              Import object
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
