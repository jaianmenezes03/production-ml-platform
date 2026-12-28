import { lazy, Suspense } from "react";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { EmptyState, LoadingState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";
import { TabLinks } from "@/components/ui/tab-link";
import { useView } from "@/lib/use-view";
import { allSources, type Incident } from "./investigation";
import { SourceCard, StepInspector } from "./step-inspector";
import { TraceWaterfall } from "./trace-waterfall";

const IncidentGraph = lazy(() => import("./incident-graph"));

const TABS = ["graph", "trace", "evidence"] as const;
const TAB_NAMES = { graph: "Graph", trace: "Trace", evidence: "Evidence" };

function Evidence({ incident }: { incident: Incident }) {
  const sources = allSources(incident);
  return (
    <Panel
      title="Evidence"
      badge={<FixtureBadge />}
      description="Every source that the investigation retrieved. A verified source exists, and its reading can still be wrong."
    >
      {sources.length === 0 ? (
        <EmptyState title="Nothing was retrieved">
          <p>No step of this investigation has a source.</p>
        </EmptyState>
      ) : (
        <div className="space-y-2">
          {sources.map(({ step, source }) => (
            <SourceCard key={source.id} source={source} from={step.name} />
          ))}
        </div>
      )}
    </Panel>
  );
}

/** The chosen step is in the address, so it stays when the view changes. */
export function Workspace({ incident }: { incident: Incident }) {
  const view = useView();
  const tab = view.pick("tab", TABS);
  const wanted = view.search.get("step");
  const step =
    incident.steps.find(({ id }) => id === wanted) ??
    incident.steps.find(({ state }) => state !== "completed") ??
    incident.steps[0];
  const select = (id: string) => {
    view.change({ step: id });
  };
  const trace = <TraceWaterfall steps={incident.steps} selected={step.id} onSelect={select} />;
  return (
    <>
      <TabLinks
        label="Views of the investigation"
        tabs={TABS.map((name) => ({
          to: view.link({ tab: name }),
          label: TAB_NAMES[name],
          active: name === tab,
        }))}
      />
      <div className="grid items-start gap-4 lg:grid-cols-12">
        <div className="min-w-0 lg:col-span-8 xl:col-span-9">
          {tab === "graph" && (
            <Panel
              title="Investigation workflow"
              badge={<FixtureBadge />}
              description={`The steps of ${incident.id}, in the order in which each one used the others.`}
            >
              <Suspense fallback={<LoadingState label="Loading the graph" />}>
                <IncidentGraph steps={incident.steps} selected={step.id} onSelect={select} />
              </Suspense>
            </Panel>
          )}
          {tab === "trace" && trace}
          {tab === "evidence" && <Evidence incident={incident} />}
        </div>
        <div className="min-w-0 lg:col-span-4 xl:col-span-3">
          <StepInspector step={step} />
        </div>
        {/* It is also the way to follow the graph without seeing it. */}
        {tab === "graph" && <div className="min-w-0 lg:col-span-12">{trace}</div>}
      </div>
    </>
  );
}
