import type { Point } from "@/components/charts/series-chart";

export interface ReleaseGate {
  name: string;
  criterion: string;
  observed: string;
  result: "passed" | "failed" | "not_run";
  reason: string;
}

export interface ReleaseEvent {
  id: string;
  at: number;
  title: string;
  detail: string;
  tone: "normal" | "problem";
  /** The record that proves it. */
  evidence: string;
}

export interface Release {
  id: string;
  version: string;
  /** What happened in the end. It is history, and not what is serving. */
  outcome: "Serving" | "Rolled back";
  startedAt: number;
  commit: string;
  digest: string;
  registeredModel: string;
  servedModel: string;
  strategy: string;
  gates: ReleaseGate[];
  events: ReleaseEvent[];
  /** Null when no telemetry was kept for this release. */
  telemetry: {
    previous: string;
    stableP95: Point[];
    candidateP95: Point[];
    /** Share of the requests, from 0 to 1. It is not the share of the replicas. */
    traffic: Point[];
    stableReplicas: Point[];
    candidateReplicas: Point[];
    errors: Point[];
  } | null;
}

export interface DeploymentState {
  environment: string;
  /** When the state was read. */
  asOf: number;
  serving: string;
  digest: string;
  replicas: { ready: number; wanted: number };
  health: string;
  latencyLimit: number;
  releases: [Release, ...Release[]];
}

const zone = { timeZone: "UTC" } as const;

export const formatMoment = (at: number): string =>
  new Date(at).toLocaleString("en-US", {
    ...zone,
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });

export const formatHour = (at: number): string =>
  new Date(at).toLocaleTimeString("en-US", {
    ...zone,
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
