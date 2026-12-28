import { useParams } from "react-router";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { PageHeader } from "@/components/data/page-header";
import { InTopBar } from "@/components/data/top-bar";
import { NotFound } from "@/components/feedback/not-found";
import { Badge } from "@/components/ui/badge";
import { Workspace } from "@/features/incidents/workspace";
import { INCIDENTS } from "@/fixtures/incidents";

export function Component() {
  const { incidentId } = useParams();
  const incident = INCIDENTS.find(({ id }) => id === incidentId);
  if (!incident) {
    return (
      <NotFound title="Incident not found" to="/incidents" back="Go to the incidents">
        There is no incident with this id.
      </NotFound>
    );
  }
  return (
    <>
      <PageHeader
        title="Investigation workspace"
        description={`${incident.title}.`}
        badges={
          <>
            <Badge tone="accent">{incident.id}</Badge>
            <Badge tone={incident.state === "Closed" ? "neutral" : "rose"}>{incident.state}</Badge>
          </>
        }
      />
      <InTopBar>
        <FixtureBadge />
      </InTopBar>
      <Workspace key={incident.id} incident={incident} />
    </>
  );
}
