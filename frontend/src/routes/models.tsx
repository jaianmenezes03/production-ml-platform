import { PageHeader } from "@/components/data/page-header";
import { Provenance } from "@/components/data/provenance";
import { HistoryBoundary } from "@/components/feedback/history-boundary";
import { CompareView } from "@/features/registry/compare-view";
import { RegistryTabs } from "@/features/registry/registry-tabs";

export function Component() {
  return (
    <HistoryBoundary>
      {(history) => (
        <>
          <PageHeader
            title="Model registry"
            description="Two versions side by side, on the same validation rows and the same simulated costs."
          >
            <Provenance history={history} source="Registry" />
          </PageHeader>
          <RegistryTabs current="compare" />
          <CompareView history={history} />
        </>
      )}
    </HistoryBoundary>
  );
}
