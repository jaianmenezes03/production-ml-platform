import { History as HistoryIcon, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { History } from "@/evidence/schema";
import { useHistory } from "@/evidence/use-history";
import { formatInstant } from "@/lib/format";
import { InTopBar } from "./top-bar";

/** In the top bar. It says that nothing on the page is live. */
export function RecordBadge({ source }: { source: string }) {
  return (
    <InTopBar>
      <p className="border-link/20 bg-accent-soft text-link inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium whitespace-nowrap">
        <HistoryIcon className="size-3.5" aria-hidden />
        <span>Historical</span>
        <span aria-hidden>·</span>
        <span>{source}</span>
      </p>
    </InTopBar>
  );
}

/** Says that the page is a record, what was measured, and how old it is. */
export function Provenance({ history, source }: { history: History; source: string }) {
  const { refetch, isFetching } = useHistory();
  return (
    <>
      <RecordBadge source={source} />
      <div className="text-ink-secondary flex items-center gap-1 text-[0.8125rem]">
        <span>
          Newest record{" "}
          <time dateTime={history.newest_record_at} className="font-mono text-xs">
            {formatInstant(history.newest_record_at)}
          </time>
        </span>
        <Button
          variant="ghost"
          size="icon"
          aria-label="Reload the recorded results"
          disabled={isFetching}
          onClick={() => void refetch()}
        >
          <RefreshCw className="size-4" aria-hidden />
        </Button>
      </div>
    </>
  );
}
