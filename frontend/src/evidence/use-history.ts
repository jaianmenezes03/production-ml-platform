import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import type { Benchmark } from "./benchmark";
import { EvidenceError, loadBenchmark, loadHistory, loadReleases } from "./load-history";
import type { Releases } from "./releases";
import type { History } from "./schema";

function useRecord<Content>(
  name: string,
  load: (signal: AbortSignal) => Promise<Content>,
): UseQueryResult<Content> {
  return useQuery({
    queryKey: [name],
    queryFn: ({ signal }) => load(signal),
    // The file only changes with a new version of the console.
    staleTime: Infinity,
    // A damaged file is still damaged the second time.
    retry: (failures, error) =>
      failures < 1 && !(error instanceof EvidenceError && error.reason === "invalid"),
  });
}

export const useHistory = (): UseQueryResult<History> => useRecord("history", loadHistory);

export const useBenchmark = (): UseQueryResult<Benchmark> => useRecord("benchmark", loadBenchmark);

export const useReleases = (): UseQueryResult<Releases> => useRecord("releases", loadReleases);
