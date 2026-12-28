import { FixtureBadge } from "@/components/data/fixture-badge";
import { PageHeader } from "@/components/data/page-header";
import { InTopBar } from "@/components/data/top-bar";
import { EvaluationStudio } from "@/features/evaluations/evaluation-studio";
import { EVALUATION_RUNS } from "@/fixtures/evaluations";

export function Component() {
  return (
    <>
      <PageHeader
        title="Evaluation studio"
        description="Compare judges under the same rubric, and open the cases where they disagree."
      />
      <InTopBar>
        <FixtureBadge />
      </InTopBar>
      <EvaluationStudio runs={EVALUATION_RUNS} />
    </>
  );
}
