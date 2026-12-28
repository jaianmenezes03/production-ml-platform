import { expect, test } from "vitest";
import {
  atConcurrency,
  comparable,
  isBlocked,
  nearest,
  type BenchmarkRun,
  type Measurement,
} from "./benchmarks";

const row = (id: string, changes: Partial<Measurement> = {}): Measurement => ({
  id,
  runtime: "native",
  workload: "single",
  hardware: "1cpu",
  concurrency: 1,
  throughput: 100,
  p50: 1,
  p95: 2,
  p99: 3,
  cpu: 0.5,
  memory: 100,
  ...changes,
});
const RUN: BenchmarkRun = {
  id: "run",
  workloads: [{ value: "single", label: "" }],
  hardware: [{ value: "1cpu", label: "" }],
  conditions: "",
  runtimes: [],
  measurements: [row("a"), row("batch", { workload: "batch" }), row("large", { hardware: "2cpu" })],
  trace: { id: "", stages: [] },
  origins: { schema: "", digest: "", data: "" },
};

test("another workload or hardware is never beside a measurement", () => {
  expect(comparable(RUN, "single", "1cpu").map(({ id }) => id)).toEqual(["a"]);
});

test("a decision that changes in ten thousand blocks a runtime", () => {
  const runtime = { id: "onnx", name: "ONNX", loadMilliseconds: 1 };
  expect(isBlocked({ ...runtime, parity: 0.9999 })).toBe(true);
  expect(isBlocked({ ...runtime, parity: 1 })).toBe(false);
});

test("a runtime without the same load is left out, and gets no value", () => {
  const runtimes = ["native", "onnx"].map((id) => ({
    id,
    name: id,
    parity: 1,
    loadMilliseconds: 1,
  }));
  const rows = [row("a"), row("b", { runtime: "onnx", concurrency: 2 })];
  expect(atConcurrency(rows, runtimes, 1).map(({ runtime }) => runtime.id)).toEqual(["native"]);
});

test("a click chooses a measured point", () => {
  const rows = [row("slow", { throughput: 100 }), row("fast", { throughput: 200 })];
  expect(nearest(rows, 151)?.id).toBe("fast");
  expect(nearest([], 151)).toBeUndefined();
});
