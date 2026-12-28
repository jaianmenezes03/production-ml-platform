import { FixtureBadge } from "@/components/data/fixture-badge";
import { PageHeader } from "@/components/data/page-header";
import { InTopBar } from "@/components/data/top-bar";
import { MonitoringView } from "@/features/monitoring/monitoring-view";
import { DRIFT_REPORT } from "@/fixtures/monitoring";

export function Component() {
  return (
    <>
      <PageHeader
        title="Model monitoring"
        description="See if the data changed, and if the performance is already known."
      />
      <InTopBar>
        <FixtureBadge />
      </InTopBar>
      <MonitoringView report={DRIFT_REPORT} />
    </>
  );
}
