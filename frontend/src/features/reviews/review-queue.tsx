import { Search } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { EmptyState } from "@/components/feedback/states";
import { FilterSelect } from "@/components/ui/filter-select";
import { Card, Panel } from "@/components/ui/panel";
import { useView } from "@/lib/use-view";
import {
  decide,
  isWaiting,
  PAGE_SIZE,
  RISK_RANGES,
  RISKS,
  selectCases,
  SORTS,
  STATUSES,
  WINDOWS,
  type QueueFilters,
  type ReviewCase,
} from "./cases";
import { CaseInspector } from "./case-inspector";
import { Pages, QueueTable } from "./queue-table";

const STATUS_CHOICES: Record<QueueFilters["status"], string> = {
  waiting: "Waiting for review",
  all: "Every state",
  approved: "Approved in review",
  declined: "Declined in review",
};
const SORT_CHOICES: Record<QueueFilters["sort"], string> = {
  score: "Score, highest first",
  amount: "Amount, highest first",
  newest: "Newest first",
};

export function ReviewQueue({ initial, now }: { initial: ReviewCase[]; now: string }) {
  const [cases, setCases] = useState(initial);
  const { caseId } = useParams();
  const navigate = useNavigate();
  const view = useView();
  const filters: QueueFilters = {
    status: view.pick("status", STATUSES),
    risk: view.pick("risk", RISKS),
    hours: view.pick("hours", WINDOWS),
    sort: view.pick("sort", SORTS),
    search: view.search.get("q") ?? "",
  };
  const found = selectCases(cases, filters, now);
  const pages = Math.max(1, Math.ceil(found.length / PAGE_SIZE));
  const page = Math.min(pages, Math.max(1, Math.trunc(Number(view.search.get("page"))) || 1));
  const start = (page - 1) * PAGE_SIZE;
  const shown = found.slice(start, start + PAGE_SIZE);
  // An address with an id that does not exist never opens another case.
  const selected = caseId === undefined ? shown[0] : cases.find(({ id }) => id === caseId);

  // Another filter starts again at the first page.
  const filter = (name: string) => (value: string) => {
    view.change({ [name]: value === "" ? null : value, page: null });
  };

  return (
    <>
      <Card className="mb-4 flex flex-wrap items-end gap-3 p-3.5 sm:p-4">
        <FilterSelect
          label="State"
          value={filters.status}
          options={STATUSES.map((value) => ({ value, label: STATUS_CHOICES[value] }))}
          onChange={filter("status")}
        />
        <FilterSelect
          label="Range of scores"
          value={filters.risk}
          options={RISKS.map((value) => ({ value, label: RISK_RANGES[value].label }))}
          onChange={filter("risk")}
        />
        <FilterSelect
          label="Time window"
          value={filters.hours}
          options={WINDOWS.map((value) => ({
            value,
            label: value === "1" ? "Last hour" : `Last ${value} hours`,
          }))}
          onChange={filter("hours")}
        />
        <label className="min-w-0 flex-1 basis-56">
          <span className="text-ink-secondary mb-1 block text-xs font-medium">Transaction id</span>
          <span className="relative block">
            <Search
              className="text-ink-secondary pointer-events-none absolute inset-y-0 left-3 my-auto size-4"
              aria-hidden
            />
            <input
              type="search"
              className="border-control bg-panel min-h-10 w-full rounded-lg border pr-3 pl-9 lg:min-h-9"
              value={filters.search}
              onChange={(event) => {
                filter("q")(event.target.value);
              }}
            />
          </span>
        </label>
        <p className="font-semibold tabular-nums lg:pb-2">
          {cases.filter(isWaiting).length} waiting
        </p>
      </Card>
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,4fr)_minmax(0,5fr)]">
        <Panel
          title={`Cases (${found.length})`}
          badge={<FixtureBadge />}
          action={
            <FilterSelect
              label="Order"
              value={filters.sort}
              options={SORTS.map((value) => ({ value, label: SORT_CHOICES[value] }))}
              onChange={filter("sort")}
            />
          }
        >
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <p role="status" className="text-ink-secondary text-xs tabular-nums">
              {found.length === 0
                ? "0 cases"
                : `${start + 1} to ${start + shown.length} of ${found.length} cases`}
            </p>
            <Pages
              page={page}
              pages={pages}
              addressOf={(number) => view.link({ page: String(number) })}
            />
          </div>
          <QueueTable
            cases={shown}
            selected={selected?.id}
            addressOf={(id) => `/reviews/${id}${view.link({})}`}
          />
        </Panel>
        {selected ? (
          <CaseInspector
            key={selected.id}
            item={selected}
            onDecide={(status, reason) => {
              const next = decide(selected, status, reason, now);
              if (next === "conflict") return;
              setCases(cases.map((item) => (item.id === next.id ? next : item)));
              // The case can leave the list, and the reader still sees what was recorded.
              void navigate(`/reviews/${next.id}${view.link({})}`, {
                replace: true,
                preventScrollReset: true,
              });
            }}
          />
        ) : (
          <Card>
            <EmptyState title={caseId === undefined ? "No case is selected" : "Case not found"}>
              <p>
                {caseId === undefined
                  ? "Choose other filters to see a case."
                  : "The queue has no case with this id."}
              </p>
            </EmptyState>
          </Card>
        )}
      </div>
    </>
  );
}
