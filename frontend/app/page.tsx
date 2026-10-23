"use client";

import { Loader2, Play, Sparkles } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { DataTable } from "@/components/data-table";
import { MediaEvidenceGrid } from "@/components/media-evidence";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Textarea } from "@/components/ui/input";
import { useQueryRun } from "@/lib/use-query-run";

const EXAMPLES = [
  "Compile the case file for claim CL-2024-00001: the claim, its policyholder email, and adjuster notes.",
  "List the policy IDs of all active policies.",
  "Find all claims whose adjuster notes mention fraud.",
  "List the distinct email addresses that appear as correspondence senders.",
  "Find accident photos and recorded statements for claim CL-2024-00001.",
];

const STATUS_VARIANT: Record<
  string,
  "pending" | "running" | "done" | "failed"
> = {
  idle: "pending",
  pending: "pending",
  planning: "running",
  validating: "running",
  executing: "running",
  done: "done",
  failed: "failed",
};

export default function AskPage() {
  const [question, setQuestion] = useState(EXAMPLES[0]);
  const { status, runId, plan, traces, result, metrics, error, run } =
    useQueryRun();
  const busy =
    status === "planning" || status === "validating" || status === "executing";

  return (
    <div className="flex flex-col gap-8">
      <section>
        <p className="text-[11px] font-semibold uppercase tracking-[1px] text-primary">
          Ask once
        </p>
        <h1 className="mt-2 font-display text-4xl leading-tight text-ink">
          Query every store in plain English.
        </h1>
        <p className="mt-3 max-w-2xl text-slate">
          CrossQuery compiles your question into a validated, read-only plan,
          runs it across PostgreSQL, MongoDB and your media library, and fuses
          the result into one attributed answer.
        </p>
      </section>

      <Card variant="cream">
        <CardContent className="pt-6">
          <Textarea
            rows={3}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="Ask a question across your connected databases..."
            className="bg-canvas"
          />
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {EXAMPLES.map((example, index) => (
              <button
                key={index}
                onClick={() => setQuestion(example)}
                className="rounded-full border border-beige-deep bg-cream-light px-3 py-1 text-left text-xs text-steel hover:border-primary hover:text-ink"
              >
                {example.length > 48 ? `${example.slice(0, 48)}...` : example}
              </button>
            ))}
          </div>
          <div className="mt-4 flex items-center gap-3">
            <Button
              onClick={() => run(question)}
              disabled={busy || !question.trim()}
            >
              {busy ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Play className="h-4 w-4" />
              )}
              {busy ? "Running" : "Run query"}
            </Button>
            <Badge variant={STATUS_VARIANT[status] ?? "pending"}>
              {status}
            </Badge>
            {runId && (
              <Link
                href={`/plan?run=${runId}`}
                className="text-sm font-medium text-primary hover:underline"
              >
                View plan
              </Link>
            )}
          </div>
        </CardContent>
      </Card>

      {error && (
        <Card className="border-failed/40 bg-failed/5">
          <CardContent className="pt-6 text-sm text-failed">
            {error}
          </CardContent>
        </Card>
      )}

      {traces.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Execution trace</CardTitle>
            <CardDescription>
              Live status of each plan step as it runs.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            {traces.map((trace) => (
              <div
                key={trace.step_id}
                className="flex items-center justify-between rounded-md border border-hairline-soft px-3 py-2 text-sm"
              >
                <div className="flex items-center gap-3">
                  <Badge variant={STATUS_VARIANT[trace.status] ?? "pending"}>
                    {trace.status}
                  </Badge>
                  <span className="font-mono text-xs text-steel">
                    {trace.step_id}
                  </span>
                  <span className="text-ink">
                    {trace.op} {trace.entity}
                  </span>
                </div>
                <span className="text-xs text-stone">
                  {trace.row_count} rows · {trace.elapsed_ms.toFixed(0)} ms
                </span>
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      {metrics && (
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          {[
            {
              label: "Planning",
              value: `${metrics.planning_ms.toFixed(0)} ms`,
            },
            {
              label: "Execution",
              value: `${metrics.execution_ms.toFixed(0)} ms`,
            },
            { label: "Sub-queries", value: metrics.subquery_count },
            { label: "Rows", value: metrics.total_rows },
          ].map((stat) => (
            <Card key={stat.label} variant="base">
              <CardContent className="pt-5">
                <p className="text-[11px] font-semibold uppercase tracking-[1px] text-stone">
                  {stat.label}
                </p>
                <p className="mt-1 font-display text-2xl text-ink">
                  {stat.value}
                </p>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {result && (
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-primary" />
              <CardTitle>Answer</CardTitle>
            </div>
            <CardDescription>
              Fused from {result.sources.join(", ")} · {result.row_count} rows
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            {result.summary && (
              <p className="rounded-md border border-beige-deep bg-cream-light px-4 py-3 text-sm text-charcoal">
                {result.summary}
              </p>
            )}
            <DataTable
              columns={result.columns}
              rows={result.rows}
              columnSources={result.column_sources}
            />
            {!!result.media?.length && (
              <section className="flex flex-col gap-3">
                <h2 className="font-display text-2xl text-ink">
                  Supporting evidence
                </h2>
                <MediaEvidenceGrid items={result.media} />
              </section>
            )}
          </CardContent>
        </Card>
      )}

      {plan && !result && (
        <Card>
          <CardHeader>
            <CardTitle>Generated plan</CardTitle>
            <CardDescription>{plan.intent}</CardDescription>
          </CardHeader>
          <CardContent className="text-sm text-steel">
            {plan.steps.length} steps · {plan.joins.length} joins
          </CardContent>
        </Card>
      )}
    </div>
  );
}
