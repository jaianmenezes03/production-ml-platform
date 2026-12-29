import type { ReactNode } from "react";
import { FieldList } from "@/components/data/field-list";
import { Code, CommitLink } from "@/components/data/identifiers";
import { RecordBadge } from "@/components/data/provenance";
import { InTopBar } from "@/components/data/top-bar";
import { EmptyState } from "@/components/feedback/states";
import { Badge } from "@/components/ui/badge";
import { FilterSelect } from "@/components/ui/filter-select";
import { Panel } from "@/components/ui/panel";
import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import { ExternalLink } from "@/components/ui/text-link";
import type { ReleaseRecord, ReleaseVersion } from "@/evidence/releases";
import { cn } from "@/lib/cn";
import { formatCount, formatInstant, formatWait } from "@/lib/format";
import { RELEASE_GUIDE_URL } from "@/lib/links";
import { useView } from "@/lib/use-view";
import {
  formatSeconds,
  lastReading,
  modelText,
  RESULTS,
  STEPS,
  thresholdText,
  VERDICTS,
} from "./record";

function NoRelease() {
  return (
    <>
      <InTopBar>
        <Badge className="rounded-full px-2.5 py-1">No release recorded</Badge>
      </InTopBar>
      <Panel title="Releases">
        <EmptyState title="No release was recorded yet">
          <p>
            Each release of the prediction API leaves a record, also when it fails. None was
            exported to this page, so nothing here says which version is serving. The champion of
            the registry is not a deployment.
          </p>
          <p>
            <ExternalLink href={RELEASE_GUIDE_URL}>How a release works</ExternalLink>
          </p>
        </EmptyState>
      </Panel>
    </>
  );
}

const VERSION_ROWS: [string, (version: ReleaseVersion) => ReactNode][] = [
  ["Model", modelText],
  [
    "Model digest",
    ({ model_digest: digest }) => (digest === null ? "Not answered" : <Code>{digest}</Code>),
  ],
  ["Image", ({ image }) => <Code>{image}</Code>],
  ["Review from", (version) => thresholdText(version, version.review_threshold)],
  ["Decline from", (version) => thresholdText(version, version.decline_threshold)],
];

function noServedText({ pods }: ReleaseRecord): string {
  if (pods === null) return "The pods were not read";
  return pods.length === 0 ? "No pod was ready" : "The pods did not agree";
}

function LastReading({ releases }: { releases: ReleaseRecord[] }) {
  const reading = lastReading(releases);
  return (
    <Panel
      title="Served at the last reading"
      description="What the ready pods said when a release ended. It is not live, and never comes from the champion."
      className="mb-4"
    >
      {reading === null ? (
        <p>No release read the pods, so the served version is not known.</p>
      ) : (
        <>
          <FieldList
            fields={[
              {
                label: "Model",
                value: reading.release.served
                  ? modelText(reading.release.served)
                  : noServedText(reading.release),
              },
              { label: "Ready pods", value: formatCount(reading.pods.length) },
              {
                label: "Release that read them",
                value: `Started ${formatInstant(reading.release.started_at)}`,
              },
            ]}
          />
          {reading.outdated && (
            <p className="text-attention mt-4 text-[0.8125rem]">
              A newer release may have changed the cluster and did not read the pods, so this can be
              out of date.
            </p>
          )}
        </>
      )}
    </Panel>
  );
}

function Versions({ release }: { release: ReleaseRecord }) {
  const { tried, served } = release;
  const cell = (
    version: ReleaseVersion | null,
    show: (version: ReleaseVersion) => ReactNode,
    otherwise: string,
  ) => (version === null ? <span className="text-ink-secondary">{otherwise}</span> : show(version));
  return (
    <Panel
      title="Tried and served"
      description="The version that the release wanted, and the one that every ready pod said at the end."
      className="lg:col-span-7"
    >
      <Table label="Tried and served">
        <thead>
          <tr>
            <TableHead>Part</TableHead>
            <TableHead>Tried</TableHead>
            <TableHead>Served at the end</TableHead>
          </tr>
        </thead>
        <tbody>
          {VERSION_ROWS.map(([name, show]) => (
            <tr key={name}>
              <TableRowHead className="whitespace-nowrap">{name}</TableRowHead>
              <TableCell className="min-w-44">
                {cell(tried, show, "It stopped before this")}
              </TableCell>
              <TableCell className="min-w-44">
                {cell(served, show, noServedText(release))}
              </TableCell>
            </tr>
          ))}
        </tbody>
      </Table>
    </Panel>
  );
}

function Outcome({ release }: { release: ReleaseRecord }) {
  const { label, tone, text } = RESULTS[release.result];
  // A version is only packed from a commit that is already on `main`, so the others may have no page.
  const published = release.tried !== null;
  return (
    <Panel
      title="How it ended"
      badge={<Badge tone={tone}>{label}</Badge>}
      description={text}
      className="lg:col-span-5"
    >
      <div className="[&_dl]:xl:grid-cols-2">
        <FieldList
          fields={[
            { label: "Started", value: formatInstant(release.started_at) },
            { label: "Time recorded", value: formatSeconds(release.seconds) },
            {
              label: "Commit",
              value:
                release.commit === null ? (
                  "Not recorded"
                ) : published ? (
                  <CommitLink commit={release.commit} />
                ) : (
                  <Code>{release.commit}</Code>
                ),
            },
            { label: "Record", value: <Code>{release.id}</Code> },
          ]}
        />
      </div>
    </Panel>
  );
}

function Events({ events }: { events: ReleaseRecord["events"] }) {
  return (
    <Panel title="Steps" description="Seconds since the release started." className="lg:col-span-5">
      {events.length === 0 ? (
        <p className="text-ink-secondary">It stopped before the first step.</p>
      ) : (
        <ol aria-label="Steps of the release" className="space-y-2.5 text-[0.8125rem]">
          {events.map(({ step, seconds }, index) => {
            const { label, problem } = STEPS[step];
            return (
              <li key={index} className="flex items-baseline gap-3">
                <span className="text-ink-secondary w-16 shrink-0 text-right font-mono tabular-nums">
                  {formatSeconds(seconds)}
                </span>
                <span className={cn(problem && "text-rose font-medium")}>{label}</span>
              </li>
            );
          })}
        </ol>
      )}
    </Panel>
  );
}

function Pods({ release }: { release: ReleaseRecord }) {
  const { pods } = release;
  return (
    <Panel
      title="Pods at the end"
      description="Every pod that was ready, with what it answered."
      className="lg:col-span-7"
    >
      {pods === null || pods.length === 0 ? (
        <p className="text-ink-secondary">{noServedText(release)}.</p>
      ) : (
        <Table label="Pods at the end">
          <thead>
            <tr>
              <TableHead>Pod</TableHead>
              <TableHead>Model</TableHead>
              <TableHead numeric>Review from</TableHead>
              <TableHead numeric>Decline from</TableHead>
            </tr>
          </thead>
          <tbody>
            {pods.map(({ name, version }) => (
              <tr key={name}>
                <TableRowHead>
                  <Code>{name}</Code>
                </TableRowHead>
                <TableCell className="whitespace-nowrap">{modelText(version)}</TableCell>
                <TableCell numeric>{thresholdText(version, version.review_threshold)}</TableCell>
                <TableCell numeric>{thresholdText(version, version.decline_threshold)}</TableCell>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </Panel>
  );
}

function Checks({ release: { checks, tried } }: { release: ReleaseRecord }) {
  return (
    <Panel
      title="Release checks"
      description="Each one asks the pods of a version for predictions with a known answer."
      className="lg:col-span-12"
    >
      {checks.length === 0 ? (
        <p className="text-ink-secondary">
          No check gave a report, which is not the same as passing.
        </p>
      ) : (
        <Table label="Release checks">
          <thead>
            <tr>
              <TableHead>Version</TableHead>
              <TableHead>Verdict</TableHead>
              <TableHead>Reason</TableHead>
              <TableHead numeric>Right answers</TableHead>
              <TableHead numeric>Slowest answer</TableHead>
              <TableHead numeric>Time</TableHead>
            </tr>
          </thead>
          <tbody>
            {checks.map(({ image, verdict, reason, seconds, pods }, index) => (
              <tr key={index}>
                <TableRowHead className="whitespace-nowrap">
                  {image === tried?.image ? "Tried" : "Old"}
                </TableRowHead>
                <TableCell>
                  <Badge tone={VERDICTS[verdict].tone}>{VERDICTS[verdict].label}</Badge>
                </TableCell>
                <TableCell className="min-w-60">{reason}</TableCell>
                <TableCell numeric>
                  {pods.map(({ right }) => formatCount(right)).join(", ") || "None asked"}
                </TableCell>
                <TableCell numeric>
                  {pods.map((pod) => formatWait(pod.slowest_milliseconds)).join(", ") ||
                    "None asked"}
                </TableCell>
                <TableCell numeric>{formatSeconds(seconds)}</TableCell>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </Panel>
  );
}

export function ReleaseRecords({ releases }: { releases: ReleaseRecord[] }) {
  const view = useView();
  const release = releases.find(({ id }) => id === view.search.get("release")) ?? releases[0];
  if (release === undefined) return <NoRelease />;
  return (
    <>
      <RecordBadge source="Releases" />
      <LastReading releases={releases} />
      <div className="mb-4 flex">
        <FilterSelect
          label="Release"
          value={release.id}
          options={releases.map(({ id, started_at, result }) => ({
            value: id,
            label: `${formatInstant(started_at)}, ${RESULTS[result].label.toLowerCase()}`,
          }))}
          onChange={(value) => {
            view.change({ release: value });
          }}
        />
      </div>
      <div className="grid items-start gap-4 lg:grid-cols-12">
        <Outcome release={release} />
        <Versions release={release} />
        <Events events={release.events} />
        <Pods release={release} />
        <Checks release={release} />
      </div>
    </>
  );
}
