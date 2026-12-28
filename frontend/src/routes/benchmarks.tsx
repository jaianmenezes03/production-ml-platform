import { PageHeader } from "@/components/data/page-header";
import { RecordBadge } from "@/components/data/provenance";
import { BenchmarkBoundary } from "@/components/feedback/history-boundary";
import { ModelBenchmark } from "@/features/inference/model-benchmark";

export function Component() {
  return (
    <>
      <PageHeader
        title="Inference lab"
        description="Inference benchmarks of the model alone. A prediction of the API also checks the request and reads the history, and takes longer."
      />
      <BenchmarkBoundary>
        {(benchmark) => (
          <>
            <RecordBadge source="Model benchmark" />
            <ModelBenchmark benchmark={benchmark} />
          </>
        )}
      </BenchmarkBoundary>
    </>
  );
}
