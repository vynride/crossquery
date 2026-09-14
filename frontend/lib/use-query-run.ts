"use client";

import { useCallback, useRef, useState } from "react";

import { api } from "./api";
import type { FusionResult, Plan, RunMetrics, StepTrace } from "./types";

export function useQueryRun() {
  const [status, setStatus] = useState("idle");
  const [runId, setRunId] = useState<string | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [traces, setTraces] = useState<StepTrace[]>([]);
  const [result, setResult] = useState<FusionResult | null>(null);
  const [metrics, setMetrics] = useState<RunMetrics | null>(null);
  const [error, setError] = useState<string | null>(null);
  const sourceRef = useRef<EventSource | null>(null);

  const reset = useCallback(() => {
    setStatus("idle");
    setPlan(null);
    setTraces([]);
    setResult(null);
    setMetrics(null);
    setError(null);
  }, []);

  const run = useCallback(async (question: string) => {
    sourceRef.current?.close();
    reset();
    setStatus("planning");
    try {
      const { run_id } = await api.submitQuery(question);
      setRunId(run_id);
      const source = new EventSource(api.streamUrl(run_id));
      sourceRef.current = source;

      const upsertTrace = (trace: StepTrace) =>
        setTraces((prev) => [
          ...prev.filter((item) => item.step_id !== trace.step_id),
          trace,
        ]);

      source.addEventListener("status", (event) => {
        setStatus(JSON.parse((event as MessageEvent).data).status);
      });
      source.addEventListener("plan_ready", (event) => {
        setPlan(JSON.parse((event as MessageEvent).data).plan);
      });
      source.addEventListener("step_started", (event) => {
        upsertTrace(JSON.parse((event as MessageEvent).data));
      });
      source.addEventListener("step_finished", (event) => {
        upsertTrace(JSON.parse((event as MessageEvent).data));
      });
      source.addEventListener("done", (event) => {
        const data = JSON.parse((event as MessageEvent).data);
        setResult(data.result);
        setMetrics(data.metrics);
        setStatus("done");
        source.close();
      });
      source.addEventListener("error", (event) => {
        const raw = (event as MessageEvent).data;
        if (raw) {
          setError(JSON.parse(raw).error);
          setStatus("failed");
          source.close();
        }
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setStatus("failed");
    }
  }, [reset]);

  return { status, runId, plan, traces, result, metrics, error, run, reset };
}
