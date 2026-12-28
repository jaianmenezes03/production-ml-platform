import { useParams } from "react-router";
import { UnavailableWorkspace } from "@/app/unavailable-workspace";
import { PAGES } from "@/app/pages";
import { NotFound } from "@/components/feedback/not-found";
import { UnavailableState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";

const page = PAGES.find((item) => item.path === "/deployments");

export function Component() {
  const { releaseId } = useParams();
  if (!page?.missing) throw new Error("The deployments page has no missing source");
  if (releaseId) {
    return (
      <NotFound title="Release not found" to="/deployments" back="Go to deployments">
        No release was recorded, so this address has no deployment.
      </NotFound>
    );
  }
  return (
    <UnavailableWorkspace
      title="Deployments"
      description="Read-only release evidence. Promotion and rollback stay in their approved commands."
      missing={page.missing}
    >
      <Panel title="Current deployment">
        <UnavailableState title="No version is serving" phase="Phase 5">
          <p>
            The champion of the <TextLink to="/models">registry</TextLink> is not a deployment.
          </p>
        </UnavailableState>
      </Panel>
      <div className="grid gap-4 xl:grid-cols-2">
        <Panel title="Canary progression">
          <UnavailableState title="No rollout telemetry" phase="Phase 5">
            <p>Replica fraction is not traffic share. Neither is shown without a record.</p>
          </UnavailableState>
        </Panel>
        <Panel title="Release gates">
          <UnavailableState title="No analysis result" phase="Phase 5">
            <p>A restored stable version is marked only when a rollback was verified.</p>
          </UnavailableState>
        </Panel>
      </div>
    </UnavailableWorkspace>
  );
}
