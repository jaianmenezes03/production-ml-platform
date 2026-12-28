import { formatNumber, formatShare } from "@/lib/format";
import type { EvaluationGroup, TrainingRun } from "./schema";

const MODELS: Record<string, string> = {
  xgboost: "XGBoost",
  logistic_regression: "Logistic regression",
};

const VARIANTS: Record<string, string> = {
  complete: "Complete",
  without_only_fraud_cards: "Trained without the cards with only fraud",
  without_card_count_30d: "Without the 30 day count",
  without_card_history: "Without the whole card history",
  without_hour: "Without the hour",
  without_amount: "Without the amount",
  without_hour_and_amount: "Without hour and amount",
  without_all: "Without all of them",
};

const PREMISES: Record<string, (value: number) => string> = {
  missed_fraud_loss_share: (value) => `Missed fraud loses ${formatShare(value)}`,
  review_cost: (value) => `Review costs ${formatNumber(value)}`,
  declined_good_cost: (value) => `Declined good transaction costs ${formatNumber(value)}`,
  review_catch_share: (value) => `Review catches ${formatShare(value)}`,
};

export const GROUPS: Record<EvaluationGroup, string> = {
  test: "Test",
  validation: "Validation",
  validation_mixed_cards: "Validation, without the cards with only fraud",
};

/** Where the numbers of a page come from. The test split was opened once, and never changes. */
export const SOURCES: Record<EvaluationGroup, string> = {
  test: "Frozen Test",
  validation: "Validation",
  validation_mixed_cards: "Validation subset",
};

// A name that is not known yet is shown as it was recorded.
export const modelLabel = (name: string): string => MODELS[name] ?? name;

export const variantLabel = (name: string | null): string =>
  name === null ? "Main training" : (VARIANTS[name] ?? name);

export function scenarioLabel(name: string): string {
  if (name === "baseline") return "Baseline";
  const [premise = "", value] = name.split("=");
  const label = PREMISES[premise];
  // An empty text would become zero.
  return label && value?.trim() && Number.isFinite(Number(value)) ? label(Number(value)) : name;
}

/** The confidence is a setting of each training. */
export function intervalLabel(run: TrainingRun): string {
  const confidence = run.parameters["bootstrap.confidence"];
  return typeof confidence === "number" ? `${formatShare(confidence)} interval` : "Interval";
}
