import { PageHeader } from "@/components/data/page-header";
import { Provenance } from "@/components/data/provenance";
import { HistoryBoundary } from "@/components/feedback/history-boundary";
import { UnavailableState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";
import { AttemptList } from "@/features/registry/attempt-list";
import { ChampionSummary } from "@/features/registry/champion-summary";
import { RegistryTabs } from "@/features/registry/registry-tabs";
import { VersionList } from "@/features/registry/version-list";

export function Component() {
  return (
    <HistoryBoundary>
      {(history) => (
        <>
          <PageHeader
            title="Model registry"
            description="The versions of the model, and every attempt to make one of them the champion."
          >
            <Provenance history={history} source="Registry" />
          </PageHeader>
          <RegistryTabs />
          <div className="space-y-5">
            <Panel
              title="Champion"
              description="The version that the rules of promotion approved. It is not a deployment."
            >
              <ChampionSummary history={history} />
            </Panel>
            <Panel title="Promotion attempts">
              <AttemptList history={history} />
            </Panel>
            <Panel title="Versions">
              <VersionList history={history} />
            </Panel>
            <Panel title="Official runs">
              <TextLink to="/registry/runs">
                Compare the {history.runs.length} official runs
              </TextLink>
            </Panel>
            <Panel title="Deployed version">
              <UnavailableState title="No version was deployed" phase="Phase 5">
                <p>Being the champion does not mean that a version is answering requests.</p>
              </UnavailableState>
            </Panel>
          </div>
        </>
      )}
    </HistoryBoundary>
  );
}
