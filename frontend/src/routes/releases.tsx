import { PageHeader } from "@/components/data/page-header";
import { ReleasesBoundary } from "@/components/feedback/history-boundary";
import { ReleaseRecords } from "@/features/deployments/release-records";

export function Component() {
  return (
    <>
      <PageHeader
        title="Deployment & reliability"
        description="How each release of the prediction API went, and which version the pods said they were serving when it ended."
      />
      <ReleasesBoundary>
        {({ releases }) => <ReleaseRecords releases={releases} />}
      </ReleasesBoundary>
    </>
  );
}
