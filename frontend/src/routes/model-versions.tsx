import { PageHeader } from "@/components/data/page-header";
import { Provenance } from "@/components/data/provenance";
import { HistoryBoundary } from "@/components/feedback/history-boundary";
import { UnavailableState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";
import { ChampionSummary } from "@/features/registry/champion-summary";
import { RegistryTabs } from "@/features/registry/registry-tabs";
import { VersionList } from "@/features/registry/version-list";

export function Component() {
  return (
    <HistoryBoundary>
      {(history) => (
        <>
          <PageHeader title="Model versions" description="Every registered version of the model.">
            <Provenance history={history} source="Registry" />
          </PageHeader>
          <RegistryTabs current="versions" />
          <div className="grid items-start gap-4 lg:grid-cols-12">
            <Panel
              title="Versions"
              action={
                <TextLink to="/models/runs">
                  Compare the {history.runs.length} official runs
                </TextLink>
              }
              className="lg:col-span-7"
            >
              <VersionList history={history} />
            </Panel>
            <div className="space-y-4 lg:col-span-5">
              <Panel
                title="Champion"
                description="The version that the rules of promotion approved. It is not a deployment."
              >
                <ChampionSummary history={history} />
              </Panel>
              <Panel title="Deployed version">
                <UnavailableState title="No version was deployed" phase="Phase 5">
                  <p>Being the champion does not mean that a version is answering requests.</p>
                </UnavailableState>
              </Panel>
            </div>
          </div>
        </>
      )}
    </HistoryBoundary>
  );
}
