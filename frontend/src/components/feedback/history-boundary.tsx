import type { ReactNode } from "react";
import { EvidenceError } from "@/evidence/load-history";
import type { History } from "@/evidence/schema";
import { useHistory } from "@/evidence/use-history";
import { formatInstant } from "@/lib/format";
import { ErrorState, LoadingState, StaleNotice } from "./states";

const describe = (error: Error): string =>
  error instanceof EvidenceError ? error.message : "The recorded results could not be read.";

/** Gives the recorded results to a page, or says why there are none. */
export function HistoryBoundary({ children }: { children: (history: History) => ReactNode }) {
  const { data, error, isFetching, dataUpdatedAt, refetch } = useHistory();
  if (data === undefined) {
    if (error === null) return <LoadingState label="Loading the recorded results" />;
    return (
      <ErrorState
        title="The recorded results are not available"
        message={describe(error)}
        onRetry={() => void refetch()}
        retrying={isFetching}
      />
    );
  }
  return (
    <>
      {error !== null && (
        <StaleNotice
          loadedAt={formatInstant(new Date(dataUpdatedAt).toISOString())}
          message={describe(error)}
        />
      )}
      {children(data)}
    </>
  );
}
