// Predictions at a constant rate, however slow the answers are. Run by tools/benchmark_cluster.py.
import { SharedArray } from "k6/data";
import exec from "k6/execution";
import http from "k6/http";
import { Trend } from "k6/metrics";

const bodies = new SharedArray("bodies", () => JSON.parse(open(__ENV.LOAD_ROWS)));
const answer = new Trend("answer_ms", true);
const requests = Number(__ENV.LOAD_REQUESTS);

export const options = {
  scenarios: {
    load: {
      executor: "constant-arrival-rate",
      rate: Number(__ENV.LOAD_PER_SECOND),
      timeUnit: "1s",
      duration: `${__ENV.LOAD_SECONDS}s`,
      preAllocatedVUs: requests,
      maxVUs: requests,
    },
  },
  // Kubernetes chooses a pod for each connection, so one that is kept would never reach a new pod.
  noConnectionReuse: true,
};

function outcomeOf(response) {
  if (response.status === 200) {
    return "ok";
  }
  if (response.status === 0) {
    return `network_${response.error_code}`;
  }
  try {
    return response.json("code") || `http_${response.status}`;
  } catch {
    return `http_${response.status}`;
  }
}

export default function () {
  const body = bodies[exec.scenario.iterationInTest % bodies.length];
  const start = Date.now();
  const response = http.post(__ENV.LOAD_URL, JSON.stringify(body), {
    headers: { "Content-Type": "application/json", "X-API-Key": __ENV.LOAD_KEY },
    timeout: `${__ENV.LOAD_TIMEOUT_MS}ms`,
  });
  const waited = Date.now() - start;
  // The duration of k6 leaves out the connection, and the caller waits for it too. Without an answer
  // k6 can give zero for both.
  const { blocked, duration } = response.timings;
  const milliseconds = response.status === 0 ? waited : blocked + duration;
  answer.add(milliseconds, { outcome: outcomeOf(response) });
}
