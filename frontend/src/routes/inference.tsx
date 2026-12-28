import { FixtureBadge } from "@/components/data/fixture-badge";
import { PageHeader } from "@/components/data/page-header";
import { InTopBar } from "@/components/data/top-bar";
import { InferenceLab } from "@/features/inference/inference-lab";
import { BENCHMARK_RUN } from "@/fixtures/inference";

export function Component() {
  return (
    <>
      <PageHeader
        title="Inference lab"
        description="Compare runtimes under the same load, without giving up equal decisions."
      />
      <InTopBar>
        <FixtureBadge />
      </InTopBar>
      <InferenceLab run={BENCHMARK_RUN} />
    </>
  );
}
