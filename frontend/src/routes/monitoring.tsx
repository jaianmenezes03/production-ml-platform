import { UnavailableWorkspace } from "@/app/unavailable-workspace";
import { PAGES } from "@/app/pages";
import { UnavailableState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";

const page = PAGES.find((item) => item.path === "/monitoring");

export function Component() {
  if (!page?.missing) throw new Error("The monitoring page has no missing source");
  return (
    <UnavailableWorkspace
      title="Monitoring"
      description="Distribution shift and label maturity, once a monitor records them."
      missing={page.missing}
    >
      <div className="grid gap-4 xl:grid-cols-2">
        <Panel title="Feature distribution">
          <UnavailableState title="No reference or current window" phase="Phase 6">
            <p>Bins, sample size and method will come from the monitoring report.</p>
          </UnavailableState>
        </Panel>
        <Panel title="Drift trend">
          <UnavailableState title="No drift metric" phase="Phase 6">
            <p>A threshold is shown only when the monitor configures one.</p>
          </UnavailableState>
        </Panel>
        <Panel title="Feature drift ranking">
          <UnavailableState title="No ranked features" phase="Phase 6">
            <p>Selecting a feature will update the distribution and the trend together.</p>
          </UnavailableState>
        </Panel>
        <Panel title="Delayed-label maturity">
          <UnavailableState title="Performance is not confirmed" phase="Phase 6">
            <p>
              Pending labels are not shown as zero, and missing performance is not shown as a
              healthy score.
            </p>
          </UnavailableState>
        </Panel>
      </div>
    </UnavailableWorkspace>
  );
}
