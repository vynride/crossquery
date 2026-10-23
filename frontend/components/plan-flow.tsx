"use client";

import {
  Background,
  Controls,
  Handle,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useMemo } from "react";

import type { Plan, StepTrace } from "@/lib/types";

type StepNodeData = {
  label: string;
  store: string;
  detail: string;
  status: string;
  kind: "step" | "join";
};

const STATUS_COLORS: Record<string, string> = {
  pending: "#a8a8a8",
  running: "#ffa110",
  done: "#1a7f37",
  failed: "#c62828",
};

function StepNode({ data }: NodeProps) {
  const nodeData = data as StepNodeData;
  return (
    <div
      className="w-56 rounded-lg border bg-canvas px-3 py-2 shadow-sm"
      style={{ borderColor: STATUS_COLORS[nodeData.status] ?? "#e5e5e5" }}
    >
      <Handle type="target" position={Position.Left} />
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-xs text-steel">{nodeData.label}</span>
        <span
          className="h-2 w-2 rounded-full"
          style={{ background: STATUS_COLORS[nodeData.status] ?? "#a8a8a8" }}
        />
      </div>
      <div className="mt-1 text-sm font-medium text-ink">
        {nodeData.kind === "join" ? "join" : nodeData.detail}
      </div>
      <div className="mt-0.5 truncate text-xs text-stone">{nodeData.store}</div>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}

const nodeTypes = { step: StepNode };

export function PlanFlow({
  plan,
  traces = [],
}: {
  plan: Plan;
  traces?: StepTrace[];
}) {
  const { nodes, edges } = useMemo(() => {
    const statusByAlias: Record<string, string> = {};
    for (const trace of traces) {
      const alias = trace.step_id.startsWith("join:")
        ? trace.step_id.slice(5)
        : undefined;
      if (alias) statusByAlias[alias] = trace.status;
    }
    for (const trace of traces) {
      const step = plan.steps.find((s) => s.id === trace.step_id);
      if (step) statusByAlias[step.produces] = trace.status;
    }

    const level: Record<string, number> = {};
    const computeLevel = (alias: string): number => {
      if (level[alias] !== undefined) return level[alias];
      level[alias] = 0;
      const step = plan.steps.find((s) => s.produces === alias);
      if (step && step.depends_on.length) {
        level[alias] =
          Math.max(...step.depends_on.map(computeLevel)) + 1;
      }
      const join = plan.joins.find((j) => j.produces === alias);
      if (join) {
        const left = join.left.split(".")[0];
        const right = join.right.split(".")[0];
        level[alias] = Math.max(computeLevel(left), computeLevel(right)) + 1;
      }
      return level[alias];
    };

    const counters: Record<number, number> = {};
    const nodes: Node[] = [];
    const edges: Edge[] = [];

    const place = (alias: string, data: StepNodeData) => {
      const lvl = computeLevel(alias);
      const row = counters[lvl] ?? 0;
      counters[lvl] = row + 1;
      nodes.push({
        id: alias,
        type: "step",
        position: { x: lvl * 280, y: row * 120 },
        data,
      });
    };

    for (const step of plan.steps) {
      const trace = traces.find((t) => t.step_id === step.id);
      place(step.produces, {
        label: step.id,
        store: step.store,
        detail: `${step.op} ${step.entity}`,
        status: trace?.status ?? statusByAlias[step.produces] ?? "pending",
        kind: "step",
      });
      for (const dep of step.depends_on) {
        edges.push({
          id: `${dep}->${step.produces}`,
          source: dep,
          target: step.produces,
          animated: true,
        });
      }
    }

    for (const join of plan.joins) {
      const left = join.left.split(".")[0];
      const right = join.right.split(".")[0];
      const trace = traces.find((t) => t.step_id === `join:${join.produces}`);
      place(join.produces, {
        label: `join:${join.produces}`,
        store: "engine",
        detail: `${join.type ?? (join.op === "lookup" ? "left" : "inner")} ${join.op ?? "join"}`,
        status: trace?.status ?? statusByAlias[join.produces] ?? "pending",
        kind: "join",
      });
      for (const source of [left, right]) {
        edges.push({
          id: `${source}->${join.produces}`,
          source,
          target: join.produces,
          label: join.type ?? (join.op === "lookup" ? "left" : "inner"),
        });
      }
    }

    return { nodes, edges };
  }, [plan, traces]);

  return (
    <div className="h-[460px] w-full overflow-hidden rounded-lg border border-hairline-soft bg-surface">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        proOptions={{ hideAttribution: true }}
      >
        <Background color="#ededed" gap={18} />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
