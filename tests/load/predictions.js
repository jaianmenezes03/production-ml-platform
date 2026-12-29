// The callers of tools/benchmark_cluster.py. Every answer is compared with the one of the batch.
import http from "k6/http";
import exec from "k6/execution";
import { SharedArray } from "k6/data";
import { Trend } from "k6/metrics";

const rows = new SharedArray("rows", () => {
  const content = JSON.parse(open("/requests/requests.json"));
  return content.rows
    .slice(0, content.timed)
    .map((row) => ({ body: JSON.stringify(row.body), score: row.score, decision: row.decision }));
});
const answered = new Trend("answered", true);
const rate = Number(__ENV.RATE);
const phase = (name, startTime, duration) => ({
  executor: "constant-arrival-rate",
  rate,
  timeUnit: "1s",
  startTime: `${startTime}s`,
  duration: `${duration}s`,
  // Enough for half a second of waiting requests, and more when a pod leaves.
  preAllocatedVUs: Math.max(10, rate),
  maxVUs: Math.max(20, 2 * rate),
  gracefulStop: "2s",
  tags: { phase: name },
  exec: name,
});

export const options = {
  scenarios: {
    settle: phase("settle", 0, Number(__ENV.SETTLE)),
    judged: phase("judged", Number(__ENV.SETTLE), Number(__ENV.SECONDS)),
  },
  // Kubernetes chooses a pod for each connection, so an open one would never see a new pod.
  noConnectionReuse: true,
  summaryTrendStats: ["count", "avg", "med", "p(95)", "p(99)", "max"],
  // k6 only counts a phase on its own when it has a threshold.
  thresholds: {
    "answered{phase:judged}": ["max>=0"],
    "dropped_iterations{phase:judged}": ["count>=0"],
    "iterations{phase:judged}": ["count>=0"],
  },
};

// One line for each, because a summary cannot group them by cause.
function fail(name, cause) {
  console.log(JSON.stringify({ phase: name, failure: cause }));
}

function predict(name) {
  const number = exec.scenario.iterationInTest;
  if (name === "judged" && number === 0) console.log(JSON.stringify({ judged: true }));
  const row = rows[number % rows.length];
  const response = http.post(__ENV.ADDRESS, row.body, {
    headers: { "Content-Type": "application/json", "X-API-Key": __ENV.KEY },
    timeout: "500ms",
  });
  if (response.status === 0) return fail(name, response.error_code === 1050 ? "timeout" : "connection");
  let answer;
  try {
    answer = response.json();
  } catch {
    return fail(name, `status_${response.status}`);
  }
  if (response.status !== 200) return fail(name, String(answer.code));
  if (answer.decision !== row.decision || !(Math.abs(answer.score - row.score) <= 1e-6)) {
    return fail(name, "wrong_answer");
  }
  // The duration of k6 leaves out the time to connect, which a caller also waits for.
  const { blocked, connecting, duration } = response.timings;
  answered.add(Math.max(blocked, connecting) + duration);
}

export const settle = () => predict("settle");
export const judged = () => predict("judged");

export function handleSummary(data) {
  const values = (metric) => data.metrics[`${metric}{phase:judged}`]?.values ?? {};
  return {
    stdout: JSON.stringify({
      answered: values("answered"),
      started: values("iterations").count ?? 0,
      dropped: values("dropped_iterations").count ?? 0,
    }),
  };
}
