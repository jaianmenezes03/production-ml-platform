import { GitCommitHorizontal, Layers, Workflow } from "lucide-react";
import type { ReactNode } from "react";
import { Code, CommitLink } from "@/components/data/identifiers";
import { EmptyState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";
import { modelLabel } from "@/evidence/labels";
import type { History } from "@/evidence/schema";
import type { ChampionRecord } from "@/evidence/select";
import { shortId } from "@/lib/format";

function Row({ icon, label, children }: { icon: ReactNode; label: string; children: ReactNode }) {
  return (
    <div className="flex items-center gap-3 [&>svg]:size-4 [&>svg]:shrink-0">
      {icon}
      <dt className="font-medium">{label}</dt>
      <dd className="min-w-0 truncate">{children}</dd>
    </div>
  );
}

export function ChampionCard({
  history,
  champion,
}: {
  history: History;
  champion: ChampionRecord | undefined;
}) {
  return (
    <Panel
      title="Model champion"
      description="Approved by the promotion gates. It is not a deployment."
      className="bg-subtle lg:col-span-4"
    >
      {champion ? (
        <>
          <p className="text-link border-grid before:bg-series-other relative border-b pb-3 text-3xl font-semibold tracking-tight before:absolute before:-bottom-px before:left-0 before:h-0.5 before:w-11">
            {modelLabel(champion.run.model)} v{champion.version.version}
          </p>
          <dl className="mt-4 space-y-3 text-[0.8125rem]">
            <Row icon={<Layers aria-hidden />} label="Registry">
              <TextLink to={`/models/versions/${champion.version.version}`}>
                {history.model_name}, version {champion.version.version}
              </TextLink>
            </Row>
            <Row icon={<Workflow aria-hidden />} label="Training run">
              <Code>{shortId(champion.run.run_id)}</Code>
            </Row>
            <Row icon={<GitCommitHorizontal aria-hidden />} label="Commit">
              <CommitLink commit={champion.run.git_commit} />
            </Row>
          </dl>
        </>
      ) : (
        <EmptyState title="No version is the champion">
          <p>No version passed every gate of the promotion.</p>
        </EmptyState>
      )}
    </Panel>
  );
}
