import { useParams } from "react-router";
import { PageHeader } from "@/components/data/page-header";
import { Provenance } from "@/components/data/provenance";
import { HistoryBoundary } from "@/components/feedback/history-boundary";
import { NotFound } from "@/components/feedback/not-found";
import { SOURCES } from "@/evidence/labels";
import { findAttempt } from "@/evidence/select";
import { AttemptDetails } from "@/features/registry/attempt-details";
import { shortId } from "@/lib/format";

export function Component() {
  const { id = "" } = useParams();
  return (
    <HistoryBoundary>
      {(history) => {
        const attempt = findAttempt(history, id);
        if (!attempt) {
          return (
            <NotFound title="Attempt not found" to="/registry" back="Go to the model registry">
              The recorded results have no promotion attempt with this id.
            </NotFound>
          );
        }
        return (
          <>
            <PageHeader
              title={`Promotion attempt ${shortId(attempt.attempt_id)}`}
              description="Measured on validation only, with simulated costs."
            >
              <Provenance history={history} source={SOURCES.validation} />
            </PageHeader>
            <AttemptDetails history={history} attempt={attempt} />
          </>
        );
      }}
    </HistoryBoundary>
  );
}
