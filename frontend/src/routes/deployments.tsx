import { FixtureBadge } from "@/components/data/fixture-badge";
import { PageHeader } from "@/components/data/page-header";
import { InTopBar } from "@/components/data/top-bar";
import { DeploymentView } from "@/features/deployments/deployment-view";
import { DEPLOYMENT_STATE } from "@/fixtures/deployments";

export function Component() {
  return (
    <>
      <PageHeader
        title="Deployment & reliability"
        description="Rebuild how a release went, and tell it apart from what is serving now."
      />
      <InTopBar>
        <FixtureBadge />
      </InTopBar>
      <DeploymentView state={DEPLOYMENT_STATE} />
    </>
  );
}
