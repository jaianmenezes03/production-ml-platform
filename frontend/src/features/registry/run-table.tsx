import {
  createColumnHelper,
  createSortedRowModel,
  rowSortingFeature,
  tableFeatures,
  useTable,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { useMemo } from "react";
import { Code, CommitLink } from "@/components/data/identifiers";
import { NotMeasured } from "@/components/data/metric-value";
import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import { cn } from "@/lib/cn";
import { modelLabel, variantLabel } from "@/evidence/labels";
import type { Evaluation, TrainingRun } from "@/evidence/schema";
import { formatCost, formatFixed, formatInstant, formatRange, shortId } from "@/lib/format";
import { SORT_COLUMNS, type RunFilters, type SortColumn } from "./run-filters";

interface Row {
  run: TrainingRun;
  evaluation: Evaluation | undefined;
}

const features = tableFeatures({ rowSortingFeature, sortedRowModel: createSortedRowModel() });
const column = createColumnHelper<typeof features, Row>();
const digits = (value: number) => formatFixed(value, 3);

// A run that was not measured stays at the end in both directions.
const measured = { sortUndefined: "last" } as const;
const unsorted = { enableSorting: false } as const;

const columns = column.columns([
  column.accessor((row) => row.run.run_id, {
    id: "run",
    header: "Run",
    ...unsorted,
    cell: ({ row }) => (
      <>
        <Code>{shortId(row.original.run.run_id)}</Code>
        {row.original.run.repeated_by !== null && (
          <span className="text-ink-secondary block text-xs">
            Repeated later by {shortId(row.original.run.repeated_by)}
          </span>
        )}
      </>
    ),
  }),
  column.accessor((row) => row.run.model, {
    id: "model",
    header: "Model",
    ...unsorted,
    cell: ({ getValue }) => modelLabel(getValue()),
  }),
  column.accessor((row) => row.run.variant, {
    id: "variant",
    header: "Variant",
    ...unsorted,
    cell: ({ getValue }) => variantLabel(getValue()),
  }),
  column.accessor((row) => row.evaluation?.metrics.pr_auc.estimate, {
    id: "pr_auc",
    header: "PR-AUC",
    ...measured,
    cell: ({ row }) => {
      const interval = row.original.evaluation?.metrics.pr_auc;
      return interval ? (
        <>
          {digits(interval.estimate)}{" "}
          <span className="text-ink-secondary">({formatRange(interval, digits)})</span>
        </>
      ) : (
        <NotMeasured />
      );
    },
  }),
  column.accessor((row) => row.evaluation?.scenarios[0].total_cost, {
    id: "cost",
    header: "Simulated cost",
    ...measured,
    cell: ({ getValue }) => {
      const cost = getValue();
      return cost === undefined ? <NotMeasured /> : formatCost(cost);
    },
  }),
  column.accessor((row) => Date.parse(row.run.started_at), {
    id: "started",
    header: "Started",
    cell: ({ row }) => formatInstant(row.original.run.started_at),
  }),
  column.accessor((row) => row.run.git_commit, {
    id: "commit",
    header: "Commit",
    ...unsorted,
    cell: ({ getValue }) => <CommitLink commit={getValue()} />,
  }),
]);

const NUMERIC = ["pr_auc", "cost"];

const sortable = (id: string): SortColumn | undefined => SORT_COLUMNS.find((name) => name === id);

export function RunTable({
  runs,
  filters,
  onSort,
}: {
  runs: TrainingRun[];
  filters: RunFilters;
  onSort: (sort: string) => void;
}) {
  const { group, sort, descending } = filters;
  const data = useMemo(
    () => runs.map((run): Row => ({ run, evaluation: run.evaluations[group] })),
    [runs, group],
  );
  const table = useTable({
    features,
    columns,
    data,
    getRowId: (row) => row.run.run_id,
    state: { sorting: [{ id: sort, desc: descending }] },
  });
  return (
    <Table label="Official runs">
      <thead>
        {table.getHeaderGroups().map((headers) => (
          <tr key={headers.id}>
            {headers.headers.map((header) => {
              const name = sortable(header.column.id);
              const title = <table.FlexRender header={header} />;
              if (name === undefined) return <TableHead key={header.id}>{title}</TableHead>;
              const active = name === sort;
              const Arrow = !active ? ArrowUpDown : descending ? ArrowDown : ArrowUp;
              return (
                <TableHead
                  key={header.id}
                  numeric={NUMERIC.includes(header.column.id)}
                  {...(active && { "aria-sort": descending ? "descending" : "ascending" })}
                >
                  <button
                    type="button"
                    className={cn(
                      "hover:text-ink inline-flex min-h-8 cursor-pointer items-center gap-1 font-medium",
                      active && "text-ink",
                    )}
                    onClick={() => {
                      onSort(active && descending ? name : `-${name}`);
                    }}
                  >
                    {title}
                    <Arrow className="size-3.5" aria-hidden />
                  </button>
                </TableHead>
              );
            })}
          </tr>
        ))}
      </thead>
      <tbody>
        {table.getRowModel().rows.map((row) => (
          <tr key={row.id}>
            {row.getAllCells().map((cell) => {
              const { id } = cell.column;
              const content = <table.FlexRender cell={cell} />;
              if (id === "run") {
                return (
                  <TableRowHead key={cell.id} className="whitespace-nowrap">
                    {content}
                  </TableRowHead>
                );
              }
              return (
                <TableCell
                  key={cell.id}
                  numeric={NUMERIC.includes(id)}
                  className={cn("whitespace-nowrap", id === "started" && "font-mono text-xs")}
                >
                  {content}
                </TableCell>
              );
            })}
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
