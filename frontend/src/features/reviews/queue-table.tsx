import { ChevronLeft, ChevronRight } from "lucide-react";
import { Link } from "react-router";
import { EmptyState } from "@/components/feedback/states";
import { Badge } from "@/components/ui/badge";
import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import { cn } from "@/lib/cn";
import { formatFixed } from "@/lib/format";
import { isWaiting, STATUS_LABELS, type ReviewCase } from "./cases";

export function StatusBadge({ item }: { item: ReviewCase }) {
  const tone = isWaiting(item) ? "rose" : item.status === "approved" ? "passed" : "blocked";
  return <Badge tone={tone}>{STATUS_LABELS[item.status]}</Badge>;
}

export function QueueTable({
  cases,
  selected,
  addressOf,
}: {
  cases: ReviewCase[];
  selected: string | undefined;
  addressOf: (id: string) => string;
}) {
  if (cases.length === 0) {
    return (
      <EmptyState title="No case has these filters">
        <p>Choose a longer time or another range of scores.</p>
      </EmptyState>
    );
  }
  return (
    <Table label="Cases" className="[&_td]:py-2.5">
      <thead>
        <tr>
          <TableHead>Transaction</TableHead>
          <TableHead numeric>Amount</TableHead>
          <TableHead numeric>Score</TableHead>
          <TableHead>Model</TableHead>
          <TableHead>Review</TableHead>
        </tr>
      </thead>
      <tbody>
        {cases.map((item) => {
          const active = item.id === selected;
          return (
            <tr key={item.id} className={cn(active && "bg-selected")}>
              <TableRowHead
                className={cn(
                  "whitespace-nowrap",
                  active && "shadow-[inset_3px_0_0_var(--color-link)]",
                )}
              >
                <Link
                  to={addressOf(item.id)}
                  preventScrollReset
                  {...(active && { "aria-current": "true" })}
                  className="text-link decoration-link/35 underline underline-offset-3"
                >
                  {item.id}
                </Link>
              </TableRowHead>
              <TableCell numeric className="font-sans">
                {formatFixed(item.amount, 2)}
              </TableCell>
              <TableCell numeric className="font-sans">
                {formatFixed(item.score, 4)}
              </TableCell>
              <TableCell>{item.modelDecision}</TableCell>
              <TableCell>
                <StatusBadge item={item} />
              </TableCell>
            </tr>
          );
        })}
      </tbody>
    </Table>
  );
}

export function Pages({
  page,
  pages,
  addressOf,
}: {
  page: number;
  pages: number;
  addressOf: (page: number) => string;
}) {
  const look =
    "flex size-10 items-center justify-center rounded-lg tabular-nums hover:bg-selected lg:size-8";
  return (
    <nav aria-label="Pages of the queue">
      <ul className="flex flex-wrap items-center gap-1">
        <li>
          {page > 1 && (
            <Link
              to={addressOf(page - 1)}
              preventScrollReset
              aria-label="Previous page"
              className={look}
            >
              <ChevronLeft className="size-4" aria-hidden />
            </Link>
          )}
        </li>
        {Array.from({ length: pages }, (_, index) => index + 1).map((number) => (
          <li key={number}>
            <Link
              to={addressOf(number)}
              preventScrollReset
              aria-label={`Page ${number}`}
              {...(number === page && { "aria-current": "page" })}
              className={cn(look, number === page && "bg-selected text-link font-semibold")}
            >
              {number}
            </Link>
          </li>
        ))}
        <li>
          {page < pages && (
            <Link
              to={addressOf(page + 1)}
              preventScrollReset
              aria-label="Next page"
              className={look}
            >
              <ChevronRight className="size-4" aria-hidden />
            </Link>
          )}
        </li>
      </ul>
    </nav>
  );
}
