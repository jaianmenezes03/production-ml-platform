import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";
import type { Benchmark } from "@/evidence/benchmark";
import { EvidenceError } from "@/evidence/load-history";
import type { Releases } from "@/evidence/releases";
import type { History } from "@/evidence/schema";
import { useBenchmark, useHistory, useReleases } from "@/evidence/use-history";
import { formatInstant } from "@/lib/format";
import { ErrorState, LoadingState, StaleNotice } from "./states";

const describe = (error: Error): string =>
  error instanceof EvidenceError ? error.message : "The recorded results could not be read.";

/** Gives the recorded results to a page, or says why there are none. */
function RecordBoundary<Content>({
  record: { data, error, isFetching, dataUpdatedAt, refetch },
  children,
}: {
  record: UseQueryResult<Content>;
  children: (content: Content) => ReactNode;
}) {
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

export function HistoryBoundary({ children }: { children: (history: History) => ReactNode }) {
  return <RecordBoundary record={useHistory()}>{children}</RecordBoundary>;
}

export function BenchmarkBoundary({ children }: { children: (benchmark: Benchmark) => ReactNode }) {
  return <RecordBoundary record={useBenchmark()}>{children}</RecordBoundary>;
}

export function ReleasesBoundary({ children }: { children: (releases: Releases) => ReactNode }) {
  return <RecordBoundary record={useReleases()}>{children}</RecordBoundary>;
}
