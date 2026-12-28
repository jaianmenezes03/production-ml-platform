import { PageHeader } from "@/components/data/page-header";
import { InTopBar } from "@/components/data/top-bar";
import { Badge } from "@/components/ui/badge";
import { BenchmarkLevels } from "@/features/registry/benchmark-levels";
import { RegistryTabs } from "@/features/registry/registry-tabs";
import { TextLink } from "@/components/ui/text-link";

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
      <p className="mb-4">
        <TextLink to="/inference">Open the Inference Lab</TextLink>
      </p>
      <BenchmarkLevels />
    </>
  );
}
