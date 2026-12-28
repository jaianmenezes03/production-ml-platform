import { PageHeader } from "@/components/data/page-header";
import { Provenance } from "@/components/data/provenance";
import { HistoryBoundary } from "@/components/feedback/history-boundary";
import { RunComparison } from "@/features/registry/run-comparison";

export function Component() {
  return (
    <HistoryBoundary>
      {(history) => (
        <>
          <PageHeader
            title="Official runs"
            description="Simulated data and simulated costs. The intervals are resampled by card, and the cost of a run has none."
          >
            <Provenance history={history} />
          </PageHeader>
          <RunComparison history={history} />
        </>
      )}
    </HistoryBoundary>
  );
}
