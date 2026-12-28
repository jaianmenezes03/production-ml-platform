import { PageHeader } from "@/components/data/page-header";
import { InTopBar } from "@/components/data/top-bar";
import { Badge } from "@/components/ui/badge";
import { BenchmarkLevels } from "@/features/registry/benchmark-levels";
import { RegistryTabs } from "@/features/registry/registry-tabs";

export function Component() {
  return (
    <>
      <PageHeader
        title="Inference benchmarks"
        description="How fast the model answers, and what each prediction needs from the machine."
      />
      <InTopBar>
        <Badge className="rounded-full px-2.5 py-1">No source yet</Badge>
      </InTopBar>
      <RegistryTabs />
      <BenchmarkLevels />
    </>
  );
}
