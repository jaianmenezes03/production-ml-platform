import { expect, test } from "vitest";
import { first, recordedHistory } from "@/test/history";
import { intervalLabel, modelLabel, scenarioLabel, variantLabel } from "./labels";

test("premises are written as in the model card", () => {
  expect(scenarioLabel("baseline")).toBe("Baseline");
  expect(scenarioLabel("missed_fraud_loss_share=0.5")).toBe("Missed fraud loses 50%");
  expect(scenarioLabel("review_cost=10")).toBe("Review costs 10");
  expect(scenarioLabel("declined_good_cost=30")).toBe("Declined good transaction costs 30");
  expect(scenarioLabel("review_catch_share=0.95")).toBe("Review catches 95%");
});

test("a name that is not known is shown as it was recorded", () => {
  expect(scenarioLabel("chargeback_fee=2")).toBe("chargeback_fee=2");
  expect(scenarioLabel("review_cost=")).toBe("review_cost=");
  expect(scenarioLabel("review_cost= ")).toBe("review_cost= ");
  expect(scenarioLabel("review_cost=high")).toBe("review_cost=high");
  expect(modelLabel("lightgbm")).toBe("lightgbm");
  expect(variantLabel("without_category")).toBe("without_category");
});

test("every recorded name has a label", () => {
  for (const run of recordedHistory().runs) {
    expect(modelLabel(run.model)).not.toBe(run.model);
    expect(variantLabel(run.variant)).not.toBe(run.variant);
    for (const { scenario } of run.evaluations.validation.scenarios) {
      expect(scenarioLabel(scenario)).not.toBe(scenario);
    }
  }
});

test("the confidence of an interval comes from the run", () => {
  const run = first(recordedHistory().runs);
  expect(intervalLabel(run)).toBe("95% interval");
  run.parameters["bootstrap.confidence"] = 0.9;
  expect(intervalLabel(run)).toBe("90% interval");
  delete run.parameters["bootstrap.confidence"];
  expect(intervalLabel(run)).toBe("Interval");
});
