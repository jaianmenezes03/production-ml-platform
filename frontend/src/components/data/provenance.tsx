import { ArrowsClockwiseIcon } from "@phosphor-icons/react/dist/csr/ArrowsClockwise";
import { ClockCounterClockwiseIcon } from "@phosphor-icons/react/dist/csr/ClockCounterClockwise";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { History } from "@/evidence/schema";
import { useHistory } from "@/evidence/use-history";
import { formatInstant } from "@/lib/format";

/** Says that the page is a record and how old it is. */
export function Provenance({ history }: { history: History }) {
  const { refetch, isFetching } = useHistory();
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Badge>
        <ClockCounterClockwiseIcon weight="duotone" aria-hidden />
        Historical
      </Badge>
      <span className="text-ink-secondary">
        Newest record{" "}
        <time dateTime={history.newest_record_at}>{formatInstant(history.newest_record_at)}</time>
      </span>
      <Button
        variant="ghost"
        size="icon"
        aria-label="Reload the recorded results"
        disabled={isFetching}
        onClick={() => void refetch()}
      >
        <ArrowsClockwiseIcon weight="duotone" size={18} aria-hidden />
      </Button>
    </div>
  );
}
