import type { BenchmarkRun, Measurement } from "@/features/inference/benchmarks";

/** Made up for the design. No benchmark ran, and the shapes say nothing about these runtimes. */

const RUNTIMES = [
  {
    id: "optimized",
    name: "XGBoost optimized",
    parity: 1,
    loadMilliseconds: 210,
    speed: 1,
    memory: 362,
  },
  {
    id: "native",
    name: "XGBoost native",
    parity: 1,
    loadMilliseconds: 340,
    speed: 0.84,
    memory: 616,
  },
  {
    id: "onnx",
    name: "ONNX Runtime",
    parity: 0.9999,
    loadMilliseconds: 180,
    speed: 1.12,
    memory: 298,
  },
];
const CONCURRENCY = [1, 2, 4, 8, 12, 16, 24, 32, 48, 64];
const WORKLOADS = [
  { value: "single", label: "One transaction in a request", weight: 1 },
  { value: "batch", label: "32 transactions in a request", weight: 5 },
] as const;
const HARDWARE = [
  { value: "1cpu", label: "1 CPU, 512 MB", power: 1 },
  { value: "2cpu", label: "2 CPU, 1 GB", power: 1.8 },
] as const;

const round = (value: number, digits = 1) => Number(value.toFixed(digits));

const measurements = RUNTIMES.flatMap((runtime) =>
  WORKLOADS.flatMap((workload) =>
    HARDWARE.flatMap((hardware) =>
      CONCURRENCY.map((concurrency): Measurement => {
        const capacity = (1300 * runtime.speed * hardware.power) / workload.weight;
        const throughput = (capacity * concurrency) / (concurrency + 5);
        const p50 = (concurrency / throughput) * 1000;
        return {
          id: `${runtime.id}-${workload.value}-${hardware.value}-${concurrency}`,
          runtime: runtime.id,
          workload: workload.value,
          hardware: hardware.value,
          concurrency,
          throughput: Math.round(throughput),
          p50: round(p50),
          p95: round(p50 * (1.35 + concurrency / 160)),
          p99: round(p50 * (1.7 + concurrency / 90)),
          cpu: round(Math.min(0.99, 0.2 + concurrency / 40), 2),
          memory: runtime.memory + concurrency,
        };
      }),
    ),
  ),
);

export const BENCHMARK_RUN: BenchmarkRun = {
  id: "fixture-run-1",
  workloads: [
    { value: WORKLOADS[0].value, label: WORKLOADS[0].label },
    { value: WORKLOADS[1].value, label: WORKLOADS[1].label },
  ],
  hardware: [
    { value: HARDWARE[0].value, label: HARDWARE[0].label },
    { value: HARDWARE[1].value, label: HARDWARE[1].label },
  ],
  conditions: "Warm process, 60 seconds for each point",
  runtimes: RUNTIMES.map(({ id, name, parity, loadMilliseconds }) => ({
    id,
    name,
    parity,
    loadMilliseconds,
  })),
  measurements,
  trace: {
    id: "fixture-trace-1",
    stages: [
      { name: "Feature lookup", milliseconds: 2.1 },
      { name: "Validation", milliseconds: 1.4 },
      { name: "Inference", milliseconds: 3.1 },
      { name: "Response", milliseconds: 0.8 },
    ],
  },
  origins: { schema: "fixture-schema-1", digest: "f1f1f1f1", data: "fixture-data-1" },
};
