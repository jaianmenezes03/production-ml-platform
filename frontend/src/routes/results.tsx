import { PageHeader } from "@/components/data/page-header";
import { Provenance } from "@/components/data/provenance";
import { HistoryBoundary } from "@/components/feedback/history-boundary";
import { SOURCES } from "@/evidence/labels";
import { FinalResults } from "@/features/overview/final-results";
import { Limitations } from "@/features/overview/limitations";
import { useSplit } from "@/features/overview/split";

export function Component() {
  const split = useSplit();
  return (
    <HistoryBoundary>
      {(history) => (
        <>
          <PageHeader
            title="Final results"
            description="Simulated data and simulated costs. Nothing here is a result on real fraud."
          >
            <Provenance history={history} source={SOURCES[split]} />
          </PageHeader>
          <div className="space-y-4">
            <FinalResults history={history} />
            <Limitations />
          </div>
        </>
      )}
    </HistoryBoundary>
  );
}
