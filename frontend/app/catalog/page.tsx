"use client";

import { RefreshCw } from "lucide-react";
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
import { api } from "@/lib/api";
import type { CatalogResponse } from "@/lib/types";

export default function CatalogPage() {
  const [catalog, setCatalog] = useState<CatalogResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setCatalog(await api.catalog());
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const refresh = async () => {
    await api.refreshCatalog();
    await load();
  };

  return (
    <div className="flex flex-col gap-6">
      <section className="flex items-end justify-between">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[1px] text-primary">
            Unified catalog
          </p>
          <h1 className="mt-2 font-display text-3xl leading-tight text-ink">
            Every store, one schema map.
          </h1>
          <p className="mt-2 max-w-2xl text-slate">
            Introspected entities, their attributes, and the candidate
            cross-store links the planner can use.
          </p>
        </div>
        <Button variant="secondary" onClick={refresh} disabled={loading}>
          <RefreshCw className={loading ? "h-4 w-4 animate-spin" : "h-4 w-4"} />
          Refresh
        </Button>
      </section>

      {error && (
        <Card className="border-failed/40 bg-failed/5">
          <CardContent className="pt-6 text-sm text-failed">{error}</CardContent>
        </Card>
      )}

      {catalog?.links && catalog.links.length > 0 && (
        <Card variant="cream">
          <CardHeader>
            <CardTitle>Candidate cross-store links</CardTitle>
            <CardDescription>
              Proposed from name, type and sampled-value overlap. The planner
              confirms which to use.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            {catalog.links.map((link, index) => (
              <div
                key={index}
                className="flex flex-wrap items-center gap-2 rounded-md border border-beige-deep bg-canvas px-3 py-2 text-sm"
              >
                <span className="font-mono text-xs text-charcoal">
                  {link.left_entity}.{link.left_attribute}
                </span>
                <span className="text-primary">↔</span>
                <span className="font-mono text-xs text-charcoal">
                  {link.right_entity}.{link.right_attribute}
                </span>
                <Badge variant="orange" className="ml-auto">
                  {link.score}
                </Badge>
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        {catalog?.stores.map((store) => (
          <Card key={store.store}>
            <CardHeader>
              <div className="flex items-center justify-between">
                <CardTitle>{store.store}</CardTitle>
                <Badge variant="dark">{store.kind}</Badge>
              </div>
              <CardDescription>
                {store.entities.length} entities
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-4">
              {store.entities.map((entity) => (
                <div
                  key={entity.name}
                  className="rounded-md border border-hairline-soft"
                >
                  <div className="flex items-center justify-between border-b border-hairline-soft bg-surface px-3 py-2">
                    <span className="font-mono text-sm text-ink">
                      {entity.name}
                    </span>
                    <span className="text-xs text-stone">
                      {entity.kind} · ~{entity.row_estimate ?? "?"} rows
                    </span>
                  </div>
                  <ul className="divide-y divide-hairline-soft">
                    {entity.attributes.map((attribute) => (
                      <li
                        key={attribute.name}
                        className="flex items-center gap-2 px-3 py-1.5 text-xs"
                      >
                        <span className="font-mono text-charcoal">
                          {attribute.name}
                        </span>
                        <span className="text-stone">
                          {attribute.data_type}
                        </span>
                        {attribute.is_key_candidate && (
                          <Badge variant="cream">key</Badge>
                        )}
                        {attribute.sample_values.length > 0 && (
                          <span className="ml-auto max-w-[45%] truncate text-muted">
                            {attribute.sample_values
                              .slice(0, 2)
                              .map((value) => String(value))
                              .join(", ")}
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </CardContent>
          </Card>
        ))}
      </div>

      {loading && !catalog && (
        <p className="text-sm text-steel">Loading catalog...</p>
      )}
    </div>
  );
}
