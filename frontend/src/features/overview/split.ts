import { useSearchParams } from "react-router";

export const SPLITS = ["test", "validation"] as const;
export type Split = (typeof SPLITS)[number];

/** In the address, so that a view can be shared. */
export function useSplit(): Split {
  const [search] = useSearchParams();
  return SPLITS.find((name) => name === search.get("split")) ?? "test";
}
