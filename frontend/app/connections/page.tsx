"use client";

import { Plus, Trash2 } from "lucide-react";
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
};

export default function ConnectionsPage() {
  const [connections, setConnections] = useState<DataSourceInfo[]>([]);
  const [form, setForm] = useState(EMPTY);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setConnections(await api.connections());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const submit = async () => {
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
    try {
      await api.addConnection({ name: form.name, kind: form.kind, config });
      setForm({ ...EMPTY, kind: form.kind });
      setError(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const test = async (id: number) => {
    await api.testConnection(id);
    await load();
  };

  const remove = async (id: number) => {
    await api.deleteConnection(id);
    await load();
  };

  const field = (key: keyof typeof EMPTY) => ({
    value: form[key],
    onChange: (event: React.ChangeEvent<HTMLInputElement>) =>
      setForm((prev) => ({ ...prev, [key]: event.target.value })),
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
          Register the databases the engine may read. Access is read-only.
        </p>
      </section>

      {error && (
        <Card className="border-failed/40 bg-failed/5">
          <CardContent className="pt-6 text-sm text-failed">{error}</CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Registered stores</CardTitle>
          <CardDescription>
            Test connectivity or remove a store.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-2">
          {connections.map((connection) => (
            <div
              key={connection.id}
              className="flex items-center gap-3 rounded-md border border-hairline-soft px-3 py-2"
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
                  onClick={() => test(connection.id)}
                >
                  Test
                </Button>
                <Button
                  size="icon"
                  variant="ghost"
                  onClick={() => remove(connection.id)}
                  aria-label="Delete connection"
                >
                  <Trash2 className="h-4 w-4 text-steel" />
                </Button>
              </div>
            </div>
          ))}
          {connections.length === 0 && (
            <p className="text-sm text-steel">No connections yet.</p>
          )}
        </CardContent>
      </Card>

      <Card variant="cream">
        <CardHeader>
          <CardTitle>Add a connection</CardTitle>
          <CardDescription>
            PostgreSQL needs host, port, database and credentials. MongoDB needs
            a URI and database.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3 sm:grid-cols-2">
          <Input placeholder="Name (e.g. postgres:analytics)" {...field("name")} />
          <select
            value={form.kind}
            onChange={(event) =>
              setForm((prev) => ({ ...prev, kind: event.target.value }))
            }
            className="h-11 rounded-md border border-hairline-strong bg-canvas px-3 text-sm text-ink"
          >
            <option value="postgres">PostgreSQL</option>
            <option value="mongo">MongoDB</option>
          </select>

          {form.kind === "postgres" ? (
            <>
              <Input placeholder="Host" {...field("host")} />
              <Input placeholder="Port" {...field("port")} />
              <Input placeholder="Database" {...field("db")} />
              <Input placeholder="User" {...field("user")} />
              <Input placeholder="Password" type="password" {...field("password")} />
            </>
          ) : (
            <>
              <Input placeholder="Mongo URI" {...field("uri")} />
              <Input placeholder="Database" {...field("db")} />
            </>
          )}

          <div className="sm:col-span-2">
            <Button onClick={submit} disabled={!form.name.trim()}>
              <Plus className="h-4 w-4" />
              Add connection
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
