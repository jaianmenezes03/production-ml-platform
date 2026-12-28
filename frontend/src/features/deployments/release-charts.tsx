import { SeriesChart, type Point } from "@/components/charts/series-chart";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { EmptyState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";
import { formatFixed, formatShare } from "@/lib/format";
import { formatHour, type Release } from "./release";

const STABLE = "var(--color-series)";
const CANDIDATE = "var(--color-series-other)";
const share = (value: number) => `${formatFixed(value * 100, 2)}%`;

function MissingTelemetry() {
  return (
    <EmptyState title="No telemetry was kept">
      <p>There are no readings for this release, which is different from readings of zero.</p>
    </EmptyState>
  );
}

const within = (points: Point[], from: number) => points.filter(({ x }) => x >= from);

export function CanaryChart({
  release,
  limit,
  from,
}: {
  release: Release;
  limit: number;
  from: number;
}) {
  const { telemetry, version, events } = release;
  return (
    <Panel
      title="Canary progression"
      badge={<FixtureBadge>Illustrative rollout</FixtureBadge>}
      description={`The p95 of both versions, and the share of the requests that ${version} received.`}
      className="lg:col-span-8"
    >
      {telemetry ? (
        <SeriesChart
          label={`p95 latency and traffic during the release of ${version}`}
          x={{ title: "Time (UTC)", format: formatHour }}
          y={{
            title: "p95 latency (ms)",
            format: (value) => formatFixed(value, 1),
            domain: [7, 11],
          }}
          right={{ title: "Share of the requests", format: formatShare, domain: [0, 1] }}
          height={300}
          threshold={{ value: limit, label: `Limit ${formatFixed(limit, 1)} ms` }}
          events={events
            .filter(({ id, at }) => (id === "analysis" || id === "rollback") && at >= from)
            .map(({ id, at, title }) => ({
              x: at,
              label: title,
              tone: id === "rollback" ? ("rose" as const) : ("accent" as const),
            }))}
          series={[
            {
              id: "stable",
              label: `${telemetry.previous}, p95`,
              color: STABLE,
              points: within(telemetry.stableP95, from),
            },
            {
              id: "candidate",
              label: `${version}, p95`,
              color: CANDIDATE,
              points: within(telemetry.candidateP95, from),
            },
            {
              id: "traffic",
              label: `${version}, share of the requests`,
              color: "var(--color-series-third)",
              points: within(telemetry.traffic, from),
              step: true,
              right: true,
            },
          ]}
        />
      ) : (
        <MissingTelemetry />
      )}
    </Panel>
  );
}

export function ReplicaChart({ release, from }: { release: Release; from: number }) {
  const { telemetry, version } = release;
  return (
    <Panel
      title="Replicas"
      badge={<FixtureBadge>Illustrative</FixtureBadge>}
      description="By version. It is not the share of the traffic."
    >
      {telemetry ? (
        <SeriesChart
          label={`Replicas during the release of ${version}`}
          x={{ title: "Time (UTC)", format: formatHour }}
          y={{ title: "Replicas", format: String, domain: [0, 6], ticks: [0, 2, 4, 6] }}
          height={180}
          series={[
            {
              id: "stable",
              label: telemetry.previous,
              color: STABLE,
              points: within(telemetry.stableReplicas, from),
              step: true,
            },
            {
              id: "candidate",
              label: version,
              color: CANDIDATE,
              points: within(telemetry.candidateReplicas, from),
              step: true,
            },
          ]}
        />
      ) : (
        <MissingTelemetry />
      )}
    </Panel>
  );
}

export function ErrorChart({ release, from }: { release: Release; from: number }) {
  const { telemetry, version } = release;
  return (
    <Panel
      title="Request errors"
      badge={<FixtureBadge>Illustrative</FixtureBadge>}
      description="Share of the requests, both versions together."
    >
      {telemetry ? (
        <SeriesChart
          label={`Request errors during the release of ${version}`}
          x={{ title: "Time (UTC)", format: formatHour }}
          y={{ title: "Errors", format: share, domain: [0, 0.002] }}
          height={180}
          series={[
            {
              id: "errors",
              label: "Requests with an error",
              color: STABLE,
              points: within(telemetry.errors, from),
            },
          ]}
        />
      ) : (
        <MissingTelemetry />
      )}
    </Panel>
  );
}
