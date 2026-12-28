import { useParams } from "react-router";
import { UnavailableWorkspace } from "@/app/unavailable-workspace";
import { PAGES } from "@/app/pages";
import { NotFound } from "@/components/feedback/not-found";
import { BenchmarkLevels } from "@/features/registry/benchmark-levels";
import { Panel } from "@/components/ui/panel";
import { UnavailableState } from "@/components/feedback/states";

const page = PAGES.find((item) => item.path === "/inference");

export function Component() {
  const { benchmarkId } = useParams();
  if (!page?.missing) throw new Error("The inference page has no missing source");
  if (benchmarkId) {
    return (
      <NotFound title="Benchmark not found" to="/inference" back="Go to the inference lab">
        No benchmark was recorded, so this address has no run.
      </NotFound>
    );
  }
  return (
    <UnavailableWorkspace
      title="Inference Lab"
      description="Runtime trade-offs of the serving stack. Separate from model quality in the registry."
      missing={page.missing}
    >
      <Panel title="Latency-throughput frontier">
        <UnavailableState title="No measured points" phase="Phase 4, task 5">
          <p>
            The chart only plots recorded benchmark rows. Nothing is interpolated, and no saturation
            region is drawn without a measurement.
          </p>
        </UnavailableState>
      </Panel>
      <Panel title="Latency breakdown">
        <UnavailableState title="No trace or aggregate method" phase="Phase 4, task 6">
          <p>
            Independent component p95 values are not added together and labeled as end-to-end p95.
          </p>
        </UnavailableState>
      </Panel>
      <BenchmarkLevels />
    </UnavailableWorkspace>
  );
}
