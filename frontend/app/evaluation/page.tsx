"use client";

import { Loader2, Play } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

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
import type { EvalReport, EvaluationRun } from "@/lib/types";

export default function EvaluationPage() {
  const [report, setReport] = useState<EvalReport | null>(null);
  const [running, setRunning] = useState(false);
  const [runs, setRuns] = useState<EvaluationRun[]>([]);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  const loadRuns = useCallback(async () => {
    try {
      setRuns(await api.evaluationRuns());
    } catch {
      /* ignore */
    }
  }, []);

  const poll = useCallback(async () => {
    const summary = await api.evaluationSummary();
    setRunning(summary.running);
    setReport(summary.report);
    if (!summary.running && timer.current) {
      clearInterval(timer.current);
      timer.current = null;
      loadRuns();
    }
  }, [loadRuns]);

  useEffect(() => {
    poll();
    loadRuns();
  }, [poll, loadRuns]);

  const start = async () => {
    await api.runEvaluation();
    setRunning(true);
    if (timer.current) clearInterval(timer.current);
    timer.current = setInterval(poll, 2000);
  };

  const summary = report?.summary;
  const scoreData = (report?.results ?? []).map((result) => ({
    id: result.id,
    score: Math.round(result.score * 100),
  }));
  const latencyData = (report?.results ?? []).map((result) => ({
    id: result.id,
    planning: Math.round(result.planning_ms),
    execution: Math.round(result.execution_ms),
  }));

  return (
    <div className="flex flex-col gap-6">
      <section className="flex items-end justify-between">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[1px] text-primary">
            Evaluation
          </p>
          <h1 className="mt-2 font-display text-3xl leading-tight text-ink">
            Correctness and latency.
          </h1>
          <p className="mt-2 max-w-2xl text-slate">
            Runs the ground-truth query suite and scores plan validity, result
            correctness and latency.
          </p>
        </div>
        <Button onClick={start} disabled={running}>
          {running ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Play className="h-4 w-4" />
          )}
          {running ? "Running suite" : "Run evaluation"}
        </Button>
      </section>

      {!summary && !running && (
        <Card>
          <CardContent className="pt-6 text-sm text-steel">
            No evaluation report yet. Run the suite to populate metrics. This
            requires a configured LLM key.
          </CardContent>
        </Card>
      )}

      {summary && (
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          {[
            { label: "Plan validity", value: `${(summary.plan_validity * 100).toFixed(0)}%` },
            { label: "Mean score", value: `${(summary.mean_score * 100).toFixed(1)}%` },
            { label: "Perfect", value: `${summary.perfect}/${summary.queries}` },
            { label: "Mean exec", value: `${summary.mean_execution_ms.toFixed(0)} ms` },
          ].map((stat) => (
            <Card key={stat.label}>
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

      {report && (
        <div className="grid gap-6 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle>Score per query</CardTitle>
              <CardDescription>Percentage match against ground truth.</CardDescription>
            </CardHeader>
            <CardContent>
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={scoreData}>
                  <CartesianGrid stroke="#ededed" vertical={false} />
                  <XAxis dataKey="id" fontSize={11} tickLine={false} />
                  <YAxis domain={[0, 100]} fontSize={11} tickLine={false} />
                  <Tooltip />
                  <Bar dataKey="score" radius={[4, 4, 0, 0]}>
                    {scoreData.map((entry) => (
                      <Cell
                        key={entry.id}
                        fill={entry.score >= 99 ? "#1a7f37" : entry.score > 0 ? "#ffa110" : "#c62828"}
                      />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Latency per query</CardTitle>
              <CardDescription>Planning and execution, milliseconds.</CardDescription>
            </CardHeader>
            <CardContent>
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={latencyData}>
                  <CartesianGrid stroke="#ededed" vertical={false} />
                  <XAxis dataKey="id" fontSize={11} tickLine={false} />
                  <YAxis fontSize={11} tickLine={false} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="planning" stackId="a" fill="#ffb83e" radius={[0, 0, 0, 0]} />
                  <Bar dataKey="execution" stackId="a" fill="#fa520f" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        </div>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Run history</CardTitle>
          <CardDescription>Every question answered, newest first.</CardDescription>
        </CardHeader>
        <CardContent>
          <div className="overflow-auto rounded-md border border-hairline-soft">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="bg-cream text-left">
                  {["Question", "Status", "Plan ms", "Exec ms", "Sub-queries", "Rows"].map(
                    (header) => (
                      <th
                        key={header}
                        className="whitespace-nowrap border-b border-beige-deep px-3 py-2 font-medium text-ink"
                      >
                        {header}
                      </th>
                    ),
                  )}
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => (
                  <tr key={run.id} className="odd:bg-canvas even:bg-surface">
                    <td className="max-w-md truncate border-b border-hairline-soft px-3 py-2 text-charcoal">
                      {run.question}
                    </td>
                    <td className="border-b border-hairline-soft px-3 py-2">
                      <Badge
                        variant={
                          run.status === "done"
                            ? "done"
                            : run.status === "failed"
                              ? "failed"
                              : "pending"
                        }
                      >
                        {run.status}
                      </Badge>
                    </td>
                    <td className="border-b border-hairline-soft px-3 py-2 text-charcoal">
                      {run.planning_ms.toFixed(0)}
                    </td>
                    <td className="border-b border-hairline-soft px-3 py-2 text-charcoal">
                      {run.execution_ms.toFixed(0)}
                    </td>
                    <td className="border-b border-hairline-soft px-3 py-2 text-charcoal">
                      {run.subquery_count}
                    </td>
                    <td className="border-b border-hairline-soft px-3 py-2 text-charcoal">
                      {run.total_rows}
                    </td>
                  </tr>
                ))}
                {runs.length === 0 && (
                  <tr>
                    <td colSpan={6} className="px-3 py-6 text-center text-sm text-steel">
                      No runs recorded yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
