import { FixtureBadge } from "@/components/data/fixture-badge";
import { PageHeader } from "@/components/data/page-header";
import { InTopBar } from "@/components/data/top-bar";
import { IncidentList } from "@/features/incidents/incident-list";
import { INCIDENTS } from "@/fixtures/incidents";

export function Component() {
  return (
    <>
      <PageHeader
        title="Incidents"
        description="Follow an investigation back to the evidence that it used."
      />
      <InTopBar>
        <FixtureBadge />
      </InTopBar>
      <IncidentList incidents={INCIDENTS} />
    </>
  );
}
