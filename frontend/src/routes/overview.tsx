import { PageHeader } from "@/components/data/page-header";
import { Provenance } from "@/components/data/provenance";
import { HistoryBoundary } from "@/components/feedback/history-boundary";
import { UnavailableState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";
import { Limitations } from "@/features/overview/limitations";
import { FinalResults } from "@/features/overview/final-results";
import { HistoricalImpact } from "@/features/overview/historical-impact";
import { OperationalPanels } from "@/features/overview/operational-panels";
import { useSplit } from "@/features/overview/split";
import { SOURCES } from "@/evidence/labels";
import { findChampion } from "@/evidence/select";

export function Component() {
  const split = useSplit();
  return (
    <HistoryBoundary>
      {(history) => {
        const champion = findChampion(history);
        const evaluation = champion?.run.evaluations[split];
        return (
          <>
            <PageHeader
              title="Overview"
              description="Historical validation of the champion on simulated data. Operational panels stay empty until their sources exist."
            >
              <Provenance history={history} source={SOURCES[split]} />
            </PageHeader>
            <div className="space-y-4">
              {evaluation && <HistoricalImpact evaluation={evaluation} />}
              <FinalResults history={history} />
              <OperationalPanels history={history} />
              <Limitations />
              <Panel title="Live service">
                <UnavailableState title="No model is serving" phase="Phase 4">
                  <p>
                    The results above are records of finished runs. They say nothing about a service
                    that is running. The <TextLink to="/playground">playground</TextLink> can ask
                    one that you started on this machine.
                  </p>
                </UnavailableState>
              </Panel>
            </div>
          </>
        );
      }}
    </HistoryBoundary>
  );
}
