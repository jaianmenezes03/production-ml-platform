import { PageHeader } from "@/components/data/page-header";
import { Provenance } from "@/components/data/provenance";
import { HistoryBoundary } from "@/components/feedback/history-boundary";
import { SOURCES } from "@/evidence/labels";
import { findChampion } from "@/evidence/select";
import { ChampionCard } from "@/features/overview/champion-card";
import { HistoricalImpact } from "@/features/overview/historical-impact";
import { IncidentActivity } from "@/features/overview/incident-activity";
import { PlatformProvenance } from "@/features/overview/platform-provenance";
import { ReplaySection } from "@/features/overview/replay-section";

export function Component() {
  return (
    <HistoryBoundary>
      {(history) => {
        const champion = findChampion(history);
        return (
          <>
            <PageHeader
              title="Risk intelligence"
              description="Recorded results on the simulated Sparkov dataset."
            >
              <Provenance history={history} source={SOURCES.test} />
            </PageHeader>
            <div className="grid gap-4 lg:grid-cols-12">
              <HistoricalImpact champion={champion} />
              <ChampionCard history={history} champion={champion} />
              <ReplaySection evaluation={champion?.run.evaluations.test} />
              <IncidentActivity />
              <PlatformProvenance history={history} champion={champion} />
            </div>
          </>
        );
      }}
    </HistoryBoundary>
  );
}
