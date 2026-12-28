import type { Bin } from "@/components/charts/histogram-chart";
import type { DriftReport } from "@/features/monitoring/report";

/** Made up for the design. No drift was measured. */

const DAY = 86_400_000;
const START = Date.parse("2026-01-08T00:00:00Z");

const bell = (position: number, center: number, width: number) =>
  Math.exp(-(((position - center) / width) ** 2) / 2);

const binsOf = (labels: string[], shift: number): Bin[] =>
  labels.map((label, index) => ({
    label,
    reference: Math.round(4700 * bell(index, labels.length * 0.4, labels.length * 0.16)),
    current: Math.round(
      (4700 - shift * 260) * bell(index, labels.length * 0.4 + shift, labels.length * 0.17),
    ),
  }));

const trendOf = (values: number[]) =>
  values.map((psi, index) => ({ day: START + index * DAY, psi }));

const AMOUNTS = [
  "10",
  "14",
  "20",
  "28",
  "38",
  "50",
  "70",
  "100",
  "140",
  "200",
  "280",
  "380",
  "500",
  "700",
  "1,000",
  "1,400",
  "2,000",
  "2,800",
  "3,800",
  "5,000",
  "7,000",
];
const HOURS = Array.from({ length: 24 }, (_, hour) => `${hour}h`);
const COUNTS = Array.from({ length: 16 }, (_, index) => String(index * 5));
const DISTANCES = Array.from({ length: 18 }, (_, index) => String(index * 8));

export const DRIFT_REPORT: DriftReport = {
  id: "fixture-report-1",
  model: "Fixture model v1",
  method: "PSI, the same bins as the reference",
  threshold: 0.1,
  features: [
    {
      id: "amount",
      name: "Amount",
      unit: "Amount",
      bins: binsOf(AMOUNTS, 4),
      trend: trendOf([0.03, 0.045, 0.06, 0.08, 0.102, 0.13, 0.16]),
    },
    {
      id: "hour",
      name: "Hour of the day",
      unit: "Hour",
      bins: binsOf(HOURS, 1.5),
      trend: trendOf([0.04, 0.05, 0.05, 0.06, 0.07, 0.08, 0.09]),
    },
    {
      id: "history",
      name: "Card history",
      unit: "Transactions in 30 days",
      bins: binsOf(COUNTS, 0.8),
      trend: trendOf([0.02, 0.03, 0.03, 0.04, 0.05, 0.05, 0.06]),
    },
    {
      id: "distance",
      name: "Distance",
      unit: "Distance (km)",
      bins: binsOf(DISTANCES, 0.4),
      trend: trendOf([0.02, 0.02, 0.03, 0.03, 0.03, 0.04, 0.04]),
    },
  ],
  incident: { id: "INC-024", day: START + 5 * DAY },
  labels: {
    confirmed: 1440,
    pending: 560,
    cohorts: [
      { day: "D+0", state: "Received", share: 0 },
      { day: "D+1", state: "Processing", share: 0.12 },
      { day: "D+2", state: "Partly labelled", share: 0.48 },
      { day: "D+3", state: "Today", share: 0.72 },
      { day: "D+5", state: "Pending", share: null },
      { day: "D+7", state: "Pending", share: null },
    ],
  },
};
