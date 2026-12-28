import { useParams } from "react-router";
import { UnavailableWorkspace } from "@/app/unavailable-workspace";
import { PAGES } from "@/app/pages";
import { NotFound } from "@/components/feedback/not-found";
import { UnavailableState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";

const page = PAGES.find((item) => item.path === "/incidents");

export function Component() {
  const { incidentId } = useParams();
  if (!page?.missing) throw new Error("The incidents page has no missing source");
  if (incidentId) {
    return (
      <NotFound title="Incident not found" to="/incidents" back="Go to incidents">
        No incident was recorded, so this address has no investigation.
      </NotFound>
    );
  }
  return (
    <UnavailableWorkspace
      title="Incidents"
      description="Investigation of a recorded workflow. There is no chat interface."
      missing={page.missing}
    >
      <Panel title="Investigation workflow">
        <UnavailableState title="No recorded execution" phase="the reliability extension">
          <p>
            The graph, the trace and the evidence list will come from recorded events. This page
            does not invent a node sequence.
          </p>
        </UnavailableState>
      </Panel>
      <div className="grid gap-4 lg:grid-cols-3">
        <Panel title="Graph">
          <p className="text-ink-secondary">A read-only graph needs recorded execution ids.</p>
        </Panel>
        <Panel title="Trace">
          <p className="text-ink-secondary">
            A waterfall uses span start, duration and parent. Concurrent spans are not summed.
          </p>
        </Panel>
        <Panel title="Evidence">
          <p className="text-ink-secondary">
            Retrieved sources stay separate from interpretation. Similarity is not a probability.
          </p>
        </Panel>
      </div>
    </UnavailableWorkspace>
  );
}
