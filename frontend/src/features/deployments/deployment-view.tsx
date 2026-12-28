import { CircleCheck, CircleDashed, CircleX, Undo2, type LucideIcon } from "lucide-react";
import { FieldList } from "@/components/data/field-list";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { Code } from "@/components/data/identifiers";
import { Settle } from "@/components/motion";
import { Badge } from "@/components/ui/badge";
import { FilterSelect } from "@/components/ui/filter-select";
import { Card, Panel } from "@/components/ui/panel";
import { TabLinks } from "@/components/ui/tab-link";
import { cn } from "@/lib/cn";
import { useView } from "@/lib/use-view";
import {
  formatMoment,
  type DeploymentState,
  type Release,
  type ReleaseEvent,
  type ReleaseGate,
} from "./release";
import { CanaryChart, ErrorChart, ReplicaChart } from "./release-charts";

const WINDOWS = ["24", "8"] as const;
const TABS = ["releases", "reliability"] as const;

const GATE_RESULTS: Record<
  ReleaseGate["result"],
  { label: string; tone: "passed" | "blocked" | "neutral"; icon: LucideIcon }
> = {
  passed: { label: "Passed", tone: "passed", icon: CircleCheck },
  failed: { label: "Failed", tone: "blocked", icon: CircleX },
  not_run: { label: "Not run", tone: "neutral", icon: CircleDashed },
};

/** What is serving now. It never comes from the release that the reader chose. */
function CurrentState({ state }: { state: DeploymentState }) {
  const { ready, wanted } = state.replicas;
  const fields = [
    [
      "Serving now",
      <Badge key="serving" tone="accent">
        {state.serving}
      </Badge>,
    ],
    ["Digest", <Code key="digest">{state.digest}</Code>],
    ["Replicas", `${ready} of ${wanted} ready`],
    [
      "Health",
      <Badge key="health" tone="passed">
        {state.health}
      </Badge>,
    ],
    ["Read at", `${formatMoment(state.asOf)} UTC`],
  ] as const;
  return (
    <Card className="mb-4 p-3.5 sm:p-4">
      <dl aria-label="Current deployment" className="flex flex-wrap items-center gap-x-8 gap-y-3">
        {fields.map(([label, value]) => (
          <div key={label} className="flex items-center gap-2.5">
            <dt className="text-ink-secondary">{label}</dt>
            <dd className="font-medium">{value}</dd>
          </div>
        ))}
        <div className="ml-auto">
          <dt className="sr-only">Source</dt>
          <dd>
            <FixtureBadge />
          </dd>
        </div>
      </dl>
    </Card>
  );
}

function Gates({ release }: { release: Release }) {
  const verified = release.events.find(({ id }) => id === "verified");
  return (
    <Panel
      title="Release gates"
      badge={<FixtureBadge>Illustrative</FixtureBadge>}
      description={`The checks of ${release.version}.`}
      className="lg:col-span-4"
    >
      <ul className="divide-grid divide-y">
        {release.gates.map(({ name, criterion, observed, result, reason }) => {
          const { label, tone, icon: Icon } = GATE_RESULTS[result];
          return (
            <li key={name} className="py-3 first:pt-0">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <h3 className="font-semibold">{name}</h3>
                  <p className="text-ink-secondary text-[0.8125rem]">{criterion}</p>
                </div>
                <Badge tone={tone}>
                  <Icon className="size-3.5" aria-hidden />
                  {label}
                </Badge>
              </div>
              <p className="mt-1.5 text-[0.8125rem]">
                Observed {observed}. {reason}
              </p>
            </li>
          );
        })}
      </ul>
      {verified && release.outcome === "Rolled back" && (
        <div className="bg-rose-soft text-rose mt-2 flex gap-3 rounded-lg p-3 text-[0.8125rem]">
          <Undo2 className="mt-0.5 size-4 shrink-0" aria-hidden />
          <p>
            <strong className="font-semibold">Rollback verified</strong> on{" "}
            {formatMoment(verified.at)} UTC. {verified.detail}
          </p>
        </div>
      )}
    </Panel>
  );
}

function Timeline({
  release,
  selected,
  onSelect,
}: {
  release: Release;
  selected: ReleaseEvent | undefined;
  onSelect: (id: string) => void;
}) {
  return (
    <Panel
      title="Release events"
      badge={<FixtureBadge>Illustrative</FixtureBadge>}
      description={`What happened with ${release.version}, in order. Choose one to see its evidence.`}
    >
      <ol>
        {release.events.map((event) => (
          <li
            key={event.id}
            className="before:bg-grid relative before:absolute before:top-0 before:bottom-0 before:left-[0.8125rem] before:w-px first:before:top-4 last:before:bottom-auto last:before:h-4"
          >
            <button
              type="button"
              aria-pressed={event === selected}
              className="hover:bg-subtle aria-pressed:bg-selected relative grid w-full cursor-pointer grid-cols-[0.75rem_minmax(0,1fr)] gap-x-3 rounded-lg px-2 py-2 text-left text-[0.8125rem] sm:grid-cols-[0.75rem_6.5rem_minmax(0,1fr)]"
              onClick={() => {
                onSelect(event.id);
              }}
            >
              <span
                aria-hidden
                className={cn(
                  "mt-1 size-3 border-2",
                  event.tone === "problem"
                    ? "border-rose bg-rose rotate-45 rounded-[2px]"
                    : "border-series bg-series rounded-full",
                )}
              />
              <span className="tabular-nums">{formatMoment(event.at)}</span>
              <span className="col-start-2 sm:col-start-3">
                <span className="block font-semibold">{event.title}</span>
                <span className="text-ink-secondary">{event.detail}</span>
              </span>
            </button>
          </li>
        ))}
      </ol>
    </Panel>
  );
}

function ReleaseInspector({
  release,
  event,
}: {
  release: Release;
  event: ReleaseEvent | undefined;
}) {
  return (
    <Panel
      title="Release inspector"
      badge={<FixtureBadge>Illustrative</FixtureBadge>}
      description="The records of the chosen release."
    >
      <div className="[&_dl]:xl:grid-cols-2">
        <FieldList
          fields={[
            { label: "Release", value: release.version },
            {
              label: "Outcome",
              value: (
                <Badge tone={release.outcome === "Serving" ? "passed" : "rose"}>
                  {release.outcome}
                </Badge>
              ),
            },
            { label: "Started", value: `${formatMoment(release.startedAt)} UTC` },
            { label: "Commit", value: <Code>{release.commit}</Code> },
            { label: "Image digest", value: <Code>{release.digest}</Code> },
            { label: "Strategy", value: release.strategy },
            { label: "Registered model", value: release.registeredModel },
            { label: "Model that answered", value: release.servedModel },
          ]}
        />
      </div>
      {event && (
        <div aria-live="polite" className="border-grid mt-4 border-t pt-4">
          <Settle key={event.id}>
            <h3 className="font-semibold">{event.title}</h3>
            <p className="text-ink-secondary mt-1">{event.detail}</p>
            <p className="mt-1.5 text-[0.8125rem]">Evidence, {event.evidence}</p>
          </Settle>
        </div>
      )}
    </Panel>
  );
}

export function DeploymentView({ state }: { state: DeploymentState }) {
  const view = useView();
  const release =
    state.releases.find(({ id }) => id === view.search.get("release")) ?? state.releases[0];
  const hours = view.pick("hours", WINDOWS);
  const tab = view.pick("tab", TABS);
  const from = state.asOf - Number(hours) * 3_600_000;
  const event =
    release.events.find(({ id }) => id === view.search.get("event")) ?? release.events.at(-1);
  return (
    <>
      <div className="mb-4 flex flex-wrap items-end gap-x-6 gap-y-3">
        <p>
          <span className="text-ink-secondary mb-1 block text-xs font-medium">Environment</span>
          <span className="flex min-h-9 items-center font-medium">{state.environment}</span>
        </p>
        <FilterSelect
          label="Release"
          value={release.id}
          options={state.releases.map(({ id, version, outcome }) => ({
            value: id,
            label: `${version}, ${outcome.toLowerCase()}`,
          }))}
          onChange={(value) => {
            view.change({ release: value, event: null });
          }}
        />
        <FilterSelect
          label="Time window"
          value={hours}
          options={WINDOWS.map((value) => ({ value, label: `Last ${value} hours` }))}
          onChange={(value) => {
            view.change({ hours: value });
          }}
        />
      </div>
      <CurrentState state={state} />
      <div className="mb-4 grid gap-4 lg:grid-cols-12">
        <CanaryChart release={release} limit={state.latencyLimit} from={from} />
        <Gates release={release} />
      </div>
      <TabLinks
        label="Views of the release"
        tabs={[
          { to: view.link({ tab: null }), label: "Releases", active: tab === "releases" },
          {
            to: view.link({ tab: "reliability" }),
            label: "Reliability",
            active: tab === "reliability",
          },
        ]}
      />
      <div className="grid items-start gap-4 lg:grid-cols-2">
        {tab === "releases" ? (
          <>
            <Timeline
              release={release}
              selected={event}
              onSelect={(id) => {
                view.change({ event: id });
              }}
            />
            <ReleaseInspector release={release} event={event} />
          </>
        ) : (
          <>
            <ReplicaChart release={release} from={from} />
            <ErrorChart release={release} from={from} />
          </>
        )}
      </div>
    </>
  );
}
