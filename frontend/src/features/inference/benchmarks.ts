export const METRICS = ["p95", "p50", "p99"] as const;
export type Metric = (typeof METRICS)[number];

/** One measurement. The page never draws anything between two of them as if it were measured. */
export interface Measurement {
  id: string;
  runtime: string;
  workload: string;
  hardware: string;
  concurrency: number;
  /** Requests in a second. */
  throughput: number;
  /** Milliseconds. */
  p50: number;
  p95: number;
  p99: number;
  /** Share of the CPU limit, from 0 to 1. */
  cpu: number;
  /** Resident memory at the end of the measurement, in MB. */
  memory: number;
}

export interface Runtime {
  id: string;
  name: string;
  /** Share of the decisions that are the same as the ones of the native model. */
  parity: number;
  loadMilliseconds: number;
}

export interface Choice {
  value: string;
  label: string;
}

export interface BenchmarkRun {
  id: string;
  workloads: [Choice, ...Choice[]];
  hardware: [Choice, ...Choice[]];
  conditions: string;
  runtimes: Runtime[];
  measurements: Measurement[];
  /** The stages of one request, so that their sum is its real duration. */
  trace: { id: string; stages: { name: string; milliseconds: number }[] };
  origins: { schema: string; digest: string; data: string };
}

export const REQUIRED_PARITY = 1;
export const isBlocked = ({ parity }: Runtime): boolean => parity < REQUIRED_PARITY;

/** Only measurements with the same workload and the same hardware can stand side by side. */
export const comparable = (run: BenchmarkRun, workload: string, hardware: string): Measurement[] =>
  run.measurements.filter((row) => row.workload === workload && row.hardware === hardware);

/** Each runtime with the same number of requests at a time. */
export function atConcurrency(rows: Measurement[], runtimes: Runtime[], concurrency: number) {
  return runtimes.flatMap((runtime) => {
    const row = rows.find(
      (item) => item.runtime === runtime.id && item.concurrency === concurrency,
    );
    return row ? [{ runtime, row }] : [];
  });
}

/** The measurement of any runtime whose throughput is the nearest to where the reader clicked. */
export const nearest = (rows: Measurement[], throughput: number): Measurement | undefined =>
  rows.toSorted(
    (a, b) => Math.abs(a.throughput - throughput) - Math.abs(b.throughput - throughput),
  )[0];
