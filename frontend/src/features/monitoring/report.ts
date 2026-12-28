import type { Bin } from "@/components/charts/histogram-chart";

export const WINDOWS = ["7", "3"] as const;

export interface FeatureDrift {
  id: string;
  name: string;
  unit: string;
  bins: Bin[];
  /** Population stability index of each day, from the oldest to the newest. */
  trend: { day: number; psi: number }[];
}

export interface DriftReport {
  id: string;
  model: string;
  method: string;
  /** Above this a feature drifted. */
  threshold: number;
  features: [FeatureDrift, ...FeatureDrift[]];
  incident: { id: string; day: number };
  labels: {
    confirmed: number;
    pending: number;
    /** Null before the day has arrived. */
    cohorts: { day: string; state: string; share: number | null }[];
  };
}

export const latestPsi = ({ trend }: FeatureDrift): number => trend.at(-1)?.psi ?? Number.NaN;

/** The feature that moved the most comes first. */
export const ranked = (report: DriftReport): FeatureDrift[] =>
  report.features.toSorted((a, b) => latestPsi(b) - latestPsi(a));

/** Days of the replay are written with the zone of the record, which is UTC. */
export const formatReplayDay = (day: number): string =>
  new Date(day).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
