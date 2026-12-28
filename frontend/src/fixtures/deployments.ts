import type { Point } from "@/components/charts/series-chart";
import type { DeploymentState } from "@/features/deployments/release";

/** Made up for the design. Nothing was deployed or rolled back. */

const START = Date.parse("2026-02-03T10:00:00Z");
const MINUTE = 60_000;
const at = (hours: number, minutes = 0) => START + (hours * 60 + minutes) * MINUTE;

const HALF_HOURS = Array.from({ length: 33 }, (_, index) => index / 2);
const line = (hours: number[], value: (hour: number) => number): Point[] =>
  hours.map((hour) => ({ x: at(hour), y: Number(value(hour).toFixed(4)) }));

/** The new version answers only while it has traffic, so it has no time before or after that. */
const WITH_CANDIDATE = HALF_HOURS.filter((hour) => hour >= 0.5 && hour <= 10);

export const DEPLOYMENT_STATE: DeploymentState = {
  environment: "Fixture cluster",
  asOf: at(16),
  serving: "v3.7.2",
  digest: "a7a7a7a7",
  replicas: { ready: 4, wanted: 4 },
  health: "Healthy",
  latencyLimit: 8.5,
  releases: [
    {
      id: "v3.8.0",
      version: "v3.8.0",
      outcome: "Rolled back",
      startedAt: at(0, 10),
      commit: "f1f1f1f",
      digest: "f1f1f1f1",
      registeredModel: "fixture-model 2",
      servedModel: "fixture-model 2",
      strategy: "Canary, up to 50% of the traffic",
      gates: [
        {
          name: "Schema compatibility",
          criterion: "The same request and answer",
          observed: "No difference",
          result: "passed",
          reason: "The contract of both versions is the same.",
        },
        {
          name: "Decision parity",
          criterion: "100% equal between offline and served",
          observed: "100%",
          result: "passed",
          reason: "The image gives the decisions that were recorded offline.",
        },
        {
          name: "Latency",
          criterion: "p95 up to 8.5 ms, with 50% of the traffic",
          observed: "9.8 ms",
          result: "failed",
          reason: "The p95 stayed above the limit for two readings, so the release stopped.",
        },
      ],
      events: [
        {
          id: "created",
          at: at(0, 2),
          title: "Release created",
          detail: "v3.8.0 was registered from Git.",
          tone: "normal",
          evidence: "Commit f1f1f1f",
        },
        {
          id: "started",
          at: at(0, 10),
          title: "Release started",
          detail: "The new version received 5% of the traffic.",
          tone: "normal",
          evidence: "Rollout step 1",
        },
        {
          id: "analysis",
          at: at(4, 5),
          title: "Analysis passed",
          detail: "Every gate passed, and the traffic went to 25%.",
          tone: "normal",
          evidence: "Analysis run 1",
        },
        {
          id: "traffic",
          at: at(7, 56),
          title: "More traffic",
          detail: "The traffic went to 50%.",
          tone: "normal",
          evidence: "Rollout step 3",
        },
        {
          id: "breach",
          at: at(10, 0),
          title: "Limit passed",
          detail: "The p95 was 9.8 ms, with a limit of 8.5 ms.",
          tone: "problem",
          evidence: "Analysis run 2",
        },
        {
          id: "rollback",
          at: at(10, 2),
          title: "Rollback started",
          detail: "All the traffic went back to v3.7.2.",
          tone: "problem",
          evidence: "Rollout abort",
        },
        {
          id: "verified",
          at: at(10, 5),
          title: "Rollback verified",
          detail: "v3.7.2 answered every request, with its own digest.",
          tone: "normal",
          evidence: "Read from the service",
        },
      ],
      telemetry: {
        previous: "v3.7.2",
        stableP95: line(HALF_HOURS, (hour) => 7.8 + Math.sin(hour / 3) * 0.12),
        candidateP95: line(
          WITH_CANDIDATE,
          (hour) => 7.85 + hour * 0.035 + (hour > 8 ? (hour - 8) * 0.8 : 0),
        ),
        traffic: [
          { x: at(0), y: 0 },
          { x: at(0, 10), y: 0.05 },
          { x: at(4, 5), y: 0.25 },
          { x: at(7, 56), y: 0.5 },
          { x: at(10, 2), y: 0 },
          { x: at(16), y: 0 },
        ],
        stableReplicas: line(HALF_HOURS, () => 4),
        candidateReplicas: line(HALF_HOURS, (hour) =>
          hour < 0.5 || hour > 10 ? 0 : hour < 8 ? 1 : 2,
        ),
        errors: line(HALF_HOURS, (hour) => 0.0004 + (hour >= 9.5 && hour <= 10 ? 0.0005 : 0)),
      },
    },
    {
      id: "v3.7.2",
      version: "v3.7.2",
      outcome: "Serving",
      startedAt: at(-190),
      commit: "a7a7a7a",
      digest: "a7a7a7a7",
      registeredModel: "fixture-model 1",
      servedModel: "fixture-model 1",
      strategy: "Canary, up to 50% of the traffic",
      gates: [
        {
          name: "Schema compatibility",
          criterion: "The same request and answer",
          observed: "No difference",
          result: "passed",
          reason: "The contract of both versions is the same.",
        },
        {
          name: "Decision parity",
          criterion: "100% equal between offline and served",
          observed: "100%",
          result: "passed",
          reason: "The image gives the decisions that were recorded offline.",
        },
        {
          name: "Latency",
          criterion: "p95 up to 8.5 ms, with 50% of the traffic",
          observed: "7.9 ms",
          result: "passed",
          reason: "The p95 stayed below the limit.",
        },
      ],
      events: [
        {
          id: "started",
          at: at(-190),
          title: "Release started",
          detail: "v3.7.2 received 5% of the traffic.",
          tone: "normal",
          evidence: "Rollout step 1",
        },
        {
          id: "finished",
          at: at(-182),
          title: "Release finished",
          detail: "v3.7.2 received all the traffic.",
          tone: "normal",
          evidence: "Rollout step 4",
        },
      ],
      telemetry: null,
    },
  ],
};
