import { Layers } from "lucide-react";
import { EmptyState } from "@/components/feedback/states";
import { FilterSelect } from "@/components/ui/filter-select";
import { Card } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";
import { modelLabel } from "@/evidence/labels";
import type { History } from "@/evidence/schema";
import { findChampion } from "@/evidence/select";
import { useView } from "@/lib/use-view";
import { incompatibilities, lastAttempt, sideOf } from "./comparison";
import { ComparisonSummary } from "./comparison-summary";
import { Lineage } from "./lineage";
import { PrecisionRecall } from "./precision-recall";
import { PromotionChecks } from "./promotion-checks";
import { VersionCard } from "./version-card";

export function CompareView({ history }: { history: History }) {
  const view = useView();
  const champion = findChampion(history);
  const others = history.versions
    .toReversed()
    .flatMap((version) =>
      version.version === champion?.version.version ? [] : (sideOf(history, version) ?? []),
    );
  const wanted = Number(view.search.get("with"));
  const challenger = others.find(({ version }) => version.version === wanted) ?? others[0];
  if (!champion || !challenger) {
    return (
      <Card>
        <EmptyState
          title={champion ? "There is no other version to compare" : "There is no champion yet"}
        >
          <p>
            A comparison needs the champion and another version.{" "}
            <TextLink to="/models/versions">See the versions</TextLink>
          </p>
        </EmptyState>
      </Card>
    );
  }
  const problems = incompatibilities(champion, challenger);
  const attempts = [
    history.attempts.find(({ attempt_id: id }) => id === champion.attemptId),
    lastAttempt(history, challenger.version.version),
  ] as const;
  return (
    <>
      <div className="mb-4 flex flex-wrap items-end gap-x-6 gap-y-3">
        <p>
          <span className="text-ink-secondary mb-1 block text-xs font-medium">Model</span>
          <span className="flex min-h-9 items-center gap-2 font-medium">
            <Layers className="text-link size-4" aria-hidden />
            {history.model_name}
          </span>
        </p>
        <FilterSelect
          label="Compare the champion with"
          value={String(challenger.version.version)}
          options={others.map(({ version, run }) => ({
            value: String(version.version),
            label: `Version ${version.version}, ${modelLabel(run.model)}`,
          }))}
          onChange={(value) => {
            view.change({ with: value });
          }}
        />
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <VersionCard side={champion} role="Champion" attempt={attempts[0]} />
        <VersionCard side={challenger} role="Challenger" attempt={attempts[1]} />
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-12">
        {problems.length > 0 ? (
          <Card className="lg:col-span-12">
            <EmptyState title="These versions cannot be compared">
              <ul className="list-disc pl-4">
                {problems.map((problem) => (
                  <li key={problem}>{problem}</li>
                ))}
              </ul>
            </EmptyState>
          </Card>
        ) : (
          <>
            <PrecisionRecall sides={[champion, challenger]} />
            <ComparisonSummary sides={[champion, challenger]} attempts={[...attempts]} />
          </>
        )}
        <Lineage
          key={challenger.version.version}
          history={history}
          side={challenger}
          attempt={attempts[1]}
        />
        <PromotionChecks attempt={attempts[1]} version={challenger.version.version} />
      </div>
    </>
  );
}
