import { lazy } from "react";
import type { DesignFixture } from "@/components/data/design-profile";
import type { Point } from "@/components/charts/series-chart";
import type { ReplayPoint } from "@/components/charts/replay-chart";
import { isWaiting } from "@/features/reviews/cases";
import { INCIDENTS } from "./incidents";
import { REVIEW_CASES } from "./reviews";

/** Every value below was made up for the design. None comes from a run, a service or a person. */

const wave = (minute: number, period: number, size: number) =>
  Math.round(Math.sin((minute / period) * 2 * Math.PI) * size);

const minuteOf = (minute: number) =>
  `${10 + Math.floor(minute / 60)}:${String(minute % 60).padStart(2, "0")}`;

const replay = Array.from({ length: 61 }, (_, minute): ReplayPoint => {
  const spike = minute >= 34 && minute <= 42 ? 420 : 0;
  return {
    time: minuteOf(minute),
    approve: 3300 + minute * 12 + wave(minute, 19, 520) + wave(minute, 7, 110),
    review: 820 + wave(minute, 23, 140) + spike / 2,
    decline: 470 + wave(minute, 17, 90) + spike,
  };
});

const curve = (precisions: number[]): Point[] =>
  precisions.map((y, index) => ({ x: index / (precisions.length - 1), y }));

const [incident] = INCIDENTS;

export const DESIGN_FIXTURE: DesignFixture = {
  charts: {
    Replay: lazy(() => import("@/components/charts/replay-chart")),
    Series: lazy(() =>
      import("@/components/charts/series-chart").then(({ SeriesChart }) => ({
        default: SeriesChart,
      })),
    ),
  },
  replay,
  incident: {
    id: incident.id,
    title: incident.title,
    detail: `${incident.openedAt}, ${incident.state.toLowerCase()}`,
  },
  curves: {
    1: curve([1, 0.998, 0.996, 0.994, 0.991, 0.986, 0.98, 0.972, 0.955, 0.9, 0.42]),
    2: curve([1, 0.94, 0.9, 0.87, 0.83, 0.78, 0.71, 0.61, 0.46, 0.24, 0.02]),
  },
  predict: () => ({
    kind: "answer",
    answer: {
      request_id: "f1".repeat(16),
      score: 0.082,
      decision: "review",
      thresholds: { review: 0.01, decline: 0.15 },
      model: { name: "fixture-model", version: 1, digest: "f1".repeat(32) },
      card_known: true,
      latest_known_transaction: "2020-06-30T18:04:00",
    },
    milliseconds: 0,
    receivedAt: "2026-01-14T10:37:26.000Z",
  }),
  contributions: [
    { feature: "Amount", value: 1.24 },
    { feature: "Hour of the day", value: 0.68 },
    { feature: "Amount against the card", value: 0.41 },
    { feature: "Category", value: 0.3 },
    { feature: "Distance", value: -0.36 },
    { feature: "Transactions in 24 hours", value: -0.42 },
    { feature: "Time since the last one", value: -0.47 },
  ],
  counts: {
    "/reviews": REVIEW_CASES.filter(isWaiting).length,
    "/incidents": INCIDENTS.filter(({ state }) => state !== "Closed").length,
  },
};
