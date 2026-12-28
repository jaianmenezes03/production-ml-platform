import { useQuery } from "@tanstack/react-query";
import { Activity } from "lucide-react";
import type { ComponentProps } from "react";
import { askReadiness, type Readiness } from "@/api/client";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatInstant } from "@/lib/format";

const STATES: Record<Readiness, { label: string; tone: ComponentProps<typeof Badge>["tone"] }> = {
  ready: { label: "Model ready", tone: "passed" },
  not_ready: { label: "Model not ready", tone: "attention" },
  unreachable: { label: "Service not reached", tone: "blocked" },
  unreadable: { label: "Unknown answer", tone: "blocked" },
};

/** Asks only when the reader wants, so a state always has the time when it was true. */
export function ServiceCheck() {
  const { data, dataUpdatedAt, isFetching, refetch } = useQuery({
    queryKey: ["readiness"],
    queryFn: ({ signal }) => askReadiness(signal),
    enabled: false,
    retry: false,
    // An old state would look like the current one after coming back to the page.
    gcTime: 0,
    networkMode: "always",
  });
  const state = data && STATES[data];
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
      <p role="status" className="text-ink-secondary flex flex-wrap items-center gap-2 text-xs">
        {state ? (
          <>
            <Badge tone={state.tone} dot>
              {state.label}
            </Badge>
            <span className="font-mono">
              {formatInstant(new Date(dataUpdatedAt).toISOString())}
            </span>
          </>
        ) : (
          "Service not checked yet"
        )}
      </p>
      <Button disabled={isFetching} onClick={() => void refetch()}>
        <Activity className="size-4" aria-hidden />
        {isFetching ? "Checking" : "Check the service"}
      </Button>
    </div>
  );
}
