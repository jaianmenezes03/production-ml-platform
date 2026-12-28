import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { EvidenceError, loadHistory } from "./load-history";
import type { History } from "./schema";

export function useHistory(): UseQueryResult<History> {
  return useQuery({
    queryKey: ["history"],
    queryFn: ({ signal }) => loadHistory(signal),
    // The file only changes with a new version of the console.
    staleTime: Infinity,
    // A damaged file is still damaged the second time.
    retry: (failures, error) =>
      failures < 1 && !(error instanceof EvidenceError && error.reason === "invalid"),
  });
}
