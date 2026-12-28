import { PageHeader } from "@/components/data/page-header";
import { Provenance } from "@/components/data/provenance";
import { HistoryBoundary } from "@/components/feedback/history-boundary";
import { UnavailableState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";
import { AttemptList } from "@/features/registry/attempt-list";
import { ChampionSummary } from "@/features/registry/champion-summary";
import { ModelComparison } from "@/features/registry/model-comparison";
import { RegistryTabs } from "@/features/registry/registry-tabs";
import { VersionList } from "@/features/registry/version-list";

export function Component() {
  return (
    <HistoryBoundary>
      {(history) => (
        <>
          <PageHeader
            title="Model Registry"
            description="The versions of the model, and every attempt to make one of them the champion."
          >
            <Provenance history={history} source="Registry" />
          </PageHeader>
          <RegistryTabs />
          <div className="space-y-4">
            <ModelComparison history={history} />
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
            <Panel title="Precision-recall curve">
              <UnavailableState
                title="The curve is only an image of the run"
                phase="a later export"
              >
                <p>
                  The recorded file has the ranking metrics, not the points of the curve. The page
                  does not draw a curve from a picture.
                </p>
              </UnavailableState>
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
