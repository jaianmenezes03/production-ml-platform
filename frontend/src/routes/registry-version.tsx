import { useParams } from "react-router";
import { PageHeader } from "@/components/data/page-header";
import { Provenance } from "@/components/data/provenance";
import { HistoryBoundary } from "@/components/feedback/history-boundary";
import { NotFound } from "@/components/feedback/not-found";
import { findVersion } from "@/evidence/select";
import { VersionDetails } from "@/features/registry/version-details";

export function Component() {
  const { number = "" } = useParams();
  return (
    <HistoryBoundary>
      {(history) => {
        // Number("1e0") is also 1, and an address should have only one form.
        const version = /^\d+$/.test(number) ? findVersion(history, Number(number)) : undefined;
        if (!version) {
          return (
            <NotFound title="Version not found" to="/registry" back="Go to the model registry">
              The recorded results have no version with this number.
            </NotFound>
          );
        }
        return (
          <>
            <PageHeader title={`Version ${version.version}`} description={history.model_name}>
              <Provenance history={history} source="Registry" />
            </PageHeader>
            <VersionDetails history={history} version={version} />
          </>
        );
      }}
    </HistoryBoundary>
  );
}
