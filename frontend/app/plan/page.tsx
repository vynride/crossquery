"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { CodeView } from "@/components/code-view";
import { PlanFlow } from "@/components/plan-flow";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { Plan, RunRecord } from "@/lib/types";

type Explain = {
  steps: { id: string; produces: string; native_query: string }[];
  joins: { id: string; produces: string; native_query: string }[];
};

const TABS = ["Graph", "Queries", "JSON"] as const;

function PlanView() {
  const params = useSearchParams();
  const runParam = params.get("run");
  const [run, setRun] = useState<RunRecord | null>(null);
  const [explain, setExplain] = useState<Explain | null>(null);
  const [tab, setTab] = useState<(typeof TABS)[number]>("Graph");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        let runId = runParam;
        if (!runId) {
          const runs = await api.evaluationRuns();
          runId = runs[0]?.id ?? null;
        }
        if (!runId) {
          if (!cancelled) setError("No runs yet. Ask a question first.");
          return;
        }
        const record = await api.getQuery(runId);
        if (cancelled) return;
        setRun(record);
        if (record.plan) {
          const explained = await api.explainPlan(record.plan);
          if (!cancelled) setExplain(explained);
        }
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      }
    }
    load();
    return () => {
      cancelled = true;
    };
  }, [runParam]);

  if (error) {
    return (
      <Card className="border-failed/40 bg-failed/5">
        <CardContent className="pt-6 text-sm text-failed">{error}</CardContent>
      </Card>
    );
  }

  if (!run) {
    return <p className="text-sm text-steel">Loading plan...</p>;
  }

  const plan: Plan | null = run.plan;
  if (!plan) {
    return (
      <Card>
        <CardContent className="pt-6 text-sm text-steel">
          This run has no stored plan ({run.status}).
        </CardContent>
      </Card>
    );
  }

  const queryByAlias: Record<string, string> = {};
  for (const step of explain?.steps ?? []) queryByAlias[step.id] = step.native_query;
  for (const join of explain?.joins ?? []) queryByAlias[join.id] = join.native_query;

  return (
    <div className="flex flex-col gap-6">
      <section>
        <p className="text-[11px] font-semibold uppercase tracking-[1px] text-primary">
          Execution plan
        </p>
        <h1 className="mt-2 font-display text-3xl leading-tight text-ink">
          {plan.intent || plan.question}
        </h1>
        <div className="mt-3 flex flex-wrap items-center gap-3 text-sm text-steel">
          <Badge
            variant={
              run.status === "done"
                ? "done"
                : run.status === "failed"
                  ? "failed"
                  : "running"
            }
          >
            {run.status}
          </Badge>
          <span>{plan.steps.length} steps</span>
          <span>{plan.joins.length} joins</span>
          {run.metrics && (
            <span>
              {run.metrics.planning_ms.toFixed(0)} ms plan ·{" "}
              {run.metrics.execution_ms.toFixed(0)} ms exec
            </span>
          )}
        </div>
      </section>

      <div className="flex items-center gap-1 border-b border-hairline">
        {TABS.map((item) => (
          <button
            key={item}
            onClick={() => setTab(item)}
            className={cn(
              "-mb-px border-b-2 px-4 py-2 text-sm font-medium",
              tab === item
                ? "border-primary text-primary"
                : "border-transparent text-steel hover:text-ink",
            )}
          >
            {item}
          </button>
        ))}
      </div>

      {tab === "Graph" && <PlanFlow plan={plan} traces={run.traces} />}

      {tab === "Queries" && (
        <div className="flex flex-col gap-4">
          {plan.steps.map((step) => (
            <Card key={step.id}>
              <CardHeader>
                <div className="flex items-center justify-between">
                  <CardTitle className="font-mono text-sm">
                    {step.id} · {step.op} {step.entity}
                  </CardTitle>
                  <Badge variant="outline">{step.store}</Badge>
                </div>
                <CardDescription>
                  produces <span className="font-mono">{step.produces}</span>
                </CardDescription>
              </CardHeader>
              <CardContent>
                <CodeView
                  value={queryByAlias[step.id] ?? JSON.stringify(step.params, null, 2)}
                  language={step.store.includes("mongo") ? "javascript" : "sql"}
                />
              </CardContent>
            </Card>
          ))}
          {plan.joins.map((join) => (
            <Card key={join.produces}>
              <CardHeader>
                <CardTitle className="font-mono text-sm">
                  {join.op ?? "join"}:{join.produces} · {join.type ?? (join.op === "lookup" ? "left" : "inner")}
                </CardTitle>
                <CardDescription>
                  {join.left} = {join.right}
                </CardDescription>
              </CardHeader>
              <CardContent>
                <CodeView
                  value={queryByAlias[`join:${join.produces}`] ?? ""}
                  language="sql"
                  height="80px"
                />
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {tab === "JSON" && (
        <Card variant="code">
          <CardContent className="pt-6">
            <CodeView
              value={JSON.stringify(plan, null, 2)}
              language="json"
              height="560px"
            />
          </CardContent>
        </Card>
      )}
    </div>
  );
}

export default function PlanPage() {
  return (
    <Suspense fallback={<p className="text-sm text-steel">Loading...</p>}>
      <PlanView />
    </Suspense>
  );
}
