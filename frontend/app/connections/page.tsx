"use client";

import { Database, Loader2, Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api";
import { mediaApi } from "@/lib/media-api";
import { message } from "@/lib/media-utils";
import type { MediaSource } from "@/lib/media-types";
import type { DataSourceInfo } from "@/lib/types";

const EMPTY = {
  name: "",
  kind: "postgres",
  host: "localhost",
  port: "55432",
  db: "insurance",
  user: "insurance",
  password: "insurance",
  uri: "mongodb://localhost:27018",
  endpoint: "localhost:59000",
  bucket: "",
  prefix: "",
  accessKey: "",
  secretKey: "",
  secure: "false",
};

export default function ConnectionsPage() {
  const [connections, setConnections] = useState<DataSourceInfo[]>([]);
  const [sources, setSources] = useState<MediaSource[]>([]);
  const [form, setForm] = useState(EMPTY);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const load = useCallback(async () => {
    try {
      const [stores, media] = await Promise.all([
        api.connections(),
        mediaApi.sources(),
      ]);
      setConnections(stores);
      setSources(media);
    } catch (err) {
      setError(message(err));
    }
  }, []);
  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), 3000);
    return () => clearInterval(timer);
  }, [load]);
  const submit = async () => {
    setSaving(true);
    setError(null);
    try {
      if (form.kind === "minio") {
        await mediaApi.connectSource({
          name: form.name,
          endpoint: form.endpoint,
          bucket: form.bucket,
          prefix: form.prefix,
          access_key: form.accessKey,
          secret_key: form.secretKey,
          secure: form.secure === "true",
          sync_interval_seconds: 60,
        });
      } else {
        const config =
          form.kind === "postgres"
            ? {
                host: form.host,
                port: Number(form.port),
                db: form.db,
                user: form.user,
                password: form.password,
              }
            : { uri: form.uri, db: form.db };
        await api.addConnection({ name: form.name, kind: form.kind, config });
      }
      setForm({ ...EMPTY, kind: form.kind });
      await load();
    } catch (err) {
      setError(message(err));
    } finally {
      setSaving(false);
    }
  };
  const manage = async (
    id: number | string,
    media: boolean,
    remove: boolean,
  ) => {
    setError(null);
    try {
      if (media) {
        if (remove) await mediaApi.disconnectSource(String(id));
        else await mediaApi.testSource(String(id));
      } else {
        if (remove) await api.deleteConnection(Number(id));
        else {
          const result = await api.testConnection(Number(id));
          if (!result.ok) throw new Error("Connection test failed");
        }
      }
      await load();
    } catch (err) {
      setError(message(err));
    }
  };
  const field = (key: keyof typeof EMPTY) => ({
    value: form[key],
    onChange: (event: React.ChangeEvent<HTMLInputElement>) =>
      setForm((previous) => ({ ...previous, [key]: event.target.value })),
  });
  return (
    <div className="flex flex-col gap-6">
      <section>
        <p className="text-[11px] font-semibold uppercase tracking-[1px] text-primary">
          Connections
        </p>
        <h1 className="mt-2 font-display text-3xl leading-tight text-ink">
          Connect your stores.
        </h1>
        <p className="mt-2 max-w-2xl text-slate">
          Connect databases and existing object stores. CrossQuery reads bucket
          contents and indexes supported media automatically.
        </p>
      </section>
      {error && (
        <Card role="alert" className="border-failed/40 bg-failed/5">
          <CardContent className="pt-6 text-sm text-failed">
            {error}
          </CardContent>
        </Card>
      )}
      <Card>
        <CardHeader>
          <CardTitle>Registered stores</CardTitle>
          <CardDescription>
            Test a connection or disconnect it. Disconnecting an object store
            removes its search index and preserves its bucket objects.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-2">
          {connections.map((connection) => (
            <div
              key={`db-${connection.id}`}
              className="flex flex-wrap items-center gap-3 rounded-md border border-hairline-soft px-3 py-2"
            >
              <span className="font-mono text-sm text-ink">
                {connection.name}
              </span>
              <Badge variant="outline">{connection.kind}</Badge>
              <Badge
                variant={connection.status === "connected" ? "done" : "pending"}
              >
                {connection.status}
              </Badge>
              <div className="ml-auto flex items-center gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => manage(connection.id, false, false)}
                >
                  Test
                </Button>
                <Button
                  size="icon"
                  variant="ghost"
                  aria-label={`Delete connection ${connection.name}`}
                  onClick={() => manage(connection.id, false, true)}
                >
                  <Trash2 className="h-4 w-4 text-steel" />
                </Button>
              </div>
            </div>
          ))}
          {sources.map((source) => (
            <div
              key={source.id}
              className="flex flex-wrap items-center gap-3 rounded-md border border-hairline-soft px-3 py-3"
            >
              <Database className="h-4 w-4 text-primary" />
              <div className="min-w-0 flex-1">
                <span className="font-mono text-sm text-ink">
                  {source.name}
                </span>
                <p className="mt-1 break-all text-xs text-stone">
                  {source.endpoint}/{source.bucket}/{source.prefix}
                </p>
              </div>
              <Badge variant="outline">MinIO</Badge>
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
              <div className="ml-auto flex items-center gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  aria-label={`Test ${source.name}`}
                  onClick={() => manage(source.id, true, false)}
                >
                  Test
                </Button>
                <Button
                  size="icon"
                  variant="ghost"
                  disabled={source.status === "syncing"}
                  aria-label={`Disconnect ${source.name}`}
                  onClick={() => manage(source.id, true, true)}
                >
                  <Trash2 className="h-4 w-4 text-steel" />
                </Button>
              </div>
            </div>
          ))}
          {!connections.length && !sources.length && (
            <p className="text-sm text-steel">No connections yet.</p>
          )}
        </CardContent>
      </Card>
      <Card variant="cream">
        <CardHeader>
          <CardTitle>Add a connection</CardTitle>
          <CardDescription>
            {form.kind === "minio"
              ? "Connect an existing MinIO or S3-compatible bucket using read credentials. Its objects are discovered immediately and synced every minute."
              : "PostgreSQL needs host, port, database and credentials. MongoDB needs a URI and database."}
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3 sm:grid-cols-2">
          <Input
            aria-label="Connection name"
            placeholder="Name (e.g. minio:claims)"
            {...field("name")}
          />
          <select
            aria-label="Connection type"
            value={form.kind}
            onChange={(event) =>
              setForm((previous) => ({ ...previous, kind: event.target.value }))
            }
            className="h-11 rounded-md border border-hairline-strong bg-canvas px-3 text-sm text-ink"
          >
            <option value="postgres">PostgreSQL</option>
            <option value="mongo">MongoDB</option>
            <option value="minio">MinIO · multimodal object store</option>
          </select>
          {form.kind === "postgres" ? (
            <>
              <Input placeholder="Host" {...field("host")} />
              <Input placeholder="Port" {...field("port")} />
              <Input placeholder="Database" {...field("db")} />
              <Input placeholder="User" {...field("user")} />
              <Input
                placeholder="Password"
                type="password"
                {...field("password")}
              />
            </>
          ) : form.kind === "mongo" ? (
            <>
              <Input placeholder="Mongo URI" {...field("uri")} />
              <Input placeholder="Database" {...field("db")} />
            </>
          ) : (
            <>
              <Input
                aria-label="Object store endpoint"
                placeholder="Endpoint, e.g. localhost:59000"
                {...field("endpoint")}
              />
              <Input
                aria-label="Bucket"
                placeholder="Existing bucket name"
                {...field("bucket")}
              />
              <Input
                aria-label="Access key"
                placeholder="Access key"
                autoComplete="off"
                {...field("accessKey")}
              />
              <Input
                aria-label="Secret key"
                placeholder="Secret key"
                type="password"
                autoComplete="new-password"
                {...field("secretKey")}
              />
              <Input
                aria-label="Object prefix"
                placeholder="Object prefix (optional), e.g. claims/"
                {...field("prefix")}
              />
              <label className="flex items-center gap-2 text-sm text-steel">
                <input
                  type="checkbox"
                  checked={form.secure === "true"}
                  onChange={(event) =>
                    setForm((previous) => ({
                      ...previous,
                      secure: String(event.target.checked),
                    }))
                  }
                />
                Use TLS (HTTPS)
              </label>
            </>
          )}
          <div className="sm:col-span-2">
            <Button
              onClick={submit}
              disabled={
                saving ||
                !form.name.trim() ||
                (form.kind === "minio" &&
                  (!form.bucket.trim() ||
                    !form.accessKey.trim() ||
                    !form.secretKey))
              }
            >
              {saving ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Plus className="h-4 w-4" />
              )}
              {saving ? "Connecting" : "Add connection"}
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
