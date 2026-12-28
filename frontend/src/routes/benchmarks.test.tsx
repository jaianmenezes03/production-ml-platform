import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { benchmarkSchema } from "@/evidence/benchmark";
import { recordedBenchmark } from "@/test/history";
import { answer, openPage } from "@/test/render";

const region = (name: string) => screen.findByRole("region", { name });

test("the comparison has the recorded medians of each runtime at its chosen threads", async () => {
  openPage("/inference");
  // The medians of the three rounds in benchmarks/model.json, worked out by hand.
  const one = await region("CPU per prediction, 1 client");
  expect(
    within(one)
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual([
    "Saved model2.69 ms 2.64 ms to 2.73 ms",
    "XGBoost, called directly0.26 ms 0.26 ms to 0.27 ms",
    "ONNX Runtime0.15 ms 0.14 ms to 0.15 ms",
  ]);
});

test("the measure goes to the address, and changes every number", async () => {
  const { router } = openPage("/inference");
  await userEvent.selectOptions(await screen.findByLabelText("Measure"), "p99_ms");
  expect(router.state.location.search).toBe("?metric=p99_ms");
  expect(await region("p99 latency, 4 clients")).toHaveTextContent(
    "XGBoost, called directly25.44 ms",
  );
  await userEvent.selectOptions(screen.getByLabelText("Measure"), "per_second");
  expect(await region("Predictions per second, 1 client")).toHaveTextContent("ONNX Runtime6,872");
  expect(await region("Runtime comparison")).toHaveTextContent("Higher is better");
});

test("the rule of ONNX Runtime does not say that the service uses it", async () => {
  openPage("/inference");
  const rule = await region("ONNX Runtime");
  expect(rule).toHaveTextContent("31.5% to 46.4%");
  expect(rule).toHaveTextContent("at least 20%");
  expect(rule).toHaveTextContent("Until then the service uses XGBoost");
});

test("every case and every parity is on the page", async () => {
  openPage("/inference");
  const cases = await region("Every case, table");
  expect(within(cases).getAllByRole("row")).toHaveLength(1 + 15);
  const parity = await region("Parity with the saved model, table");
  expect(within(parity).getAllByRole("row")).toHaveLength(1 + 4);
  expect(parity).toHaveTextContent("277,973");
});

test("a damaged benchmark shows no number", async () => {
  const { fetchFile } = openPage("/inference");
  fetchFile.mockImplementation(() => Promise.resolve(answer({ kind: "other" })));
  expect(await screen.findByRole("alert")).toHaveTextContent("damaged");
  expect(screen.getByRole("main")).not.toHaveTextContent(/\d\s*(ms|%|MB)/);
});

test("a rule that its own numbers deny is refused", () => {
  const benchmark = recordedBenchmark();
  benchmark.onnx_rule.passed = false;
  expect(benchmarkSchema.safeParse(benchmark).success).toBe(false);
});

test("a median outside of its rounds is refused", () => {
  const benchmark = recordedBenchmark();
  for (const item of benchmark.cases) item.p50_ms.median = item.p50_ms.highest + 1;
  expect(benchmarkSchema.safeParse(benchmark).success).toBe(false);
});
