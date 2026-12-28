import { PageHeader } from "@/components/data/page-header";
import { Provenance } from "@/components/data/provenance";
import { HistoryBoundary } from "@/components/feedback/history-boundary";
import { SOURCES } from "@/evidence/labels";
import type { History } from "@/evidence/schema";
import { RegistryTabs } from "@/features/registry/registry-tabs";
import { RunComparison } from "@/features/registry/run-comparison";
import { useRunFilters } from "@/features/registry/run-filters";

function Runs({ history }: { history: History }) {
  const { filters } = useRunFilters(history.runs);
  return (
    <>
      <PageHeader
        title="Official runs"
        description="Simulated data and simulated costs. The intervals are resampled by card, and the cost of a run has none."
      >
        <Provenance history={history} source={SOURCES[filters.group]} />
      </PageHeader>
      <RegistryTabs current="versions" />
      <RunComparison history={history} />
    </>
  );
}

export function Component() {
  return <HistoryBoundary>{(history) => <Runs history={history} />}</HistoryBoundary>;
}
