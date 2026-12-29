import { createContext, use, type ComponentType } from "react";
import type { Outcome } from "@/api/client";
import type { PredictionRequest } from "@/api/contract";
import type { Contribution } from "@/components/charts/attribution-chart";
import type { ReplayPoint } from "@/components/charts/replay-chart";
import type { Point, SeriesChartProps } from "@/components/charts/series-chart";

/**
 * Made-up values for the parts of a page that have no source yet. Only the design profile has them,
 * and each one is labelled on the page.
 */
export interface DesignFixture {
  /** Charts that no recorded data can fill yet, so the real console does not carry them. */
  charts: {
    Replay: ComponentType<{ points: ReplayPoint[] }>;
    Series: ComponentType<SeriesChartProps>;
  };
  replay: ReplayPoint[];
  incident: { id: string; title: string; detail: string };
  /** Points of a precision and recall curve, for each version. */
  curves: Record<number, Point[]>;
  predict: (request: PredictionRequest) => Outcome;
  contributions: Contribution[];
  /** Work that waits, for the menu. */
  counts: Record<string, number>;
}

export const DesignProfile = createContext<DesignFixture | null>(null);

/** Known when the console is built, so the files that people use have none of the made-up parts. */
export const IS_REAL_BUILD = import.meta.env.PROD && import.meta.env.MODE !== "design-fixture";

/** Null in the console that people use. */
export const useDesignFixture = (): DesignFixture | null => use(DesignProfile);
