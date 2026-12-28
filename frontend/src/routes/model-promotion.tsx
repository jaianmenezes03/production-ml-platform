import { PageHeader } from "@/components/data/page-header";
import { Provenance } from "@/components/data/provenance";
import { HistoryBoundary } from "@/components/feedback/history-boundary";
import { Panel } from "@/components/ui/panel";
import { ExternalLink } from "@/components/ui/text-link";
import { AttemptList } from "@/features/registry/attempt-list";
import { RegistryTabs } from "@/features/registry/registry-tabs";
import { PROMOTION_RULES_URL } from "@/lib/links";

export function Component() {
  return (
    <HistoryBoundary>
      {(history) => (
        <>
          <PageHeader
            title="Promotion evidence"
            description="Every attempt to make a version the champion, with the result of its gates."
          >
            <Provenance history={history} source="Registry" />
          </PageHeader>
          <RegistryTabs current="promotion" />
          <Panel
            title="Promotion attempts"
            action={<ExternalLink href={PROMOTION_RULES_URL}>Rules of the gates</ExternalLink>}
          >
            <AttemptList history={history} />
          </Panel>
        </>
      )}
    </HistoryBoundary>
  );
}
