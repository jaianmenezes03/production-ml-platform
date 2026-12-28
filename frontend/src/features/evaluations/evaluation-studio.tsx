import { ChevronLeft, ChevronRight } from "lucide-react";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { EmptyState } from "@/components/feedback/states";
import { Settle } from "@/components/motion";
import { Button } from "@/components/ui/button";
import { FilterSelect } from "@/components/ui/filter-select";
import { Panel } from "@/components/ui/panel";
import { cn } from "@/lib/cn";
import { formatFixed } from "@/lib/format";
import { useView } from "@/lib/use-view";
import { CriteriaMatrix } from "./criteria-matrix";
import { JudgeScatter } from "./judge-charts";
import { JudgeTable } from "./judge-table";
import {
  comparableRuns,
  disagrees,
  resultOf,
  type Criterion,
  type EvaluationCase,
  type EvaluationRun,
} from "./results";
import { VerdictMark } from "./verdict-badge";

function CaseInspector({
  run,
  item,
  criterion,
  judge: chosen,
  position,
  total,
  onMove,
}: {
  run: EvaluationRun;
  item: EvaluationCase;
  criterion: Criterion;
  judge: string;
  position: number;
  total: number;
  onMove: (step: number) => void;
}) {
  return (
    <Panel
      title={criterion.name}
      badge={<FixtureBadge>Illustrative</FixtureBadge>}
      description={item.id}
      action={
        <div className="flex items-center gap-2">
          <Button
            size="icon"
            aria-label="Previous case"
            disabled={position === 0}
            onClick={() => {
              onMove(-1);
            }}
          >
            <ChevronLeft className="size-4" aria-hidden />
          </Button>
          <span role="status" className="text-[0.8125rem] tabular-nums">
            {position + 1} of {total}
          </span>
          <Button
            size="icon"
            aria-label="Next case"
            disabled={position === total - 1}
            onClick={() => {
              onMove(1);
            }}
          >
            <ChevronRight className="size-4" aria-hidden />
          </Button>
        </div>
      }
      className="xl:col-span-5"
    >
      <Settle key={`${item.id}-${criterion.id}`} className="space-y-5">
        <div>
          <h3 className="font-semibold">Rubric</h3>
          <p className="text-ink-secondary mt-1">{criterion.rubric}</p>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          {[
            ["Response", item.response],
            ["Evidence", item.evidence],
          ].map(([title, text]) => (
            <div key={title}>
              <h3 className="font-semibold">{title}</h3>
              <blockquote className="border-grid bg-subtle mt-1.5 rounded-lg border p-3 text-[0.8125rem]">
                {text}
              </blockquote>
            </div>
          ))}
        </div>
        <div>
          <h3 className="font-semibold">Judge results</h3>
          <ul className="divide-grid mt-1 divide-y">
            {run.judges.map((judge) => {
              const { verdict, rationale } = resultOf(item, criterion.id, judge.id);
              return (
                <li
                  key={judge.id}
                  className={cn(
                    "grid gap-x-3 gap-y-1 rounded-md px-2 py-2.5 text-[0.8125rem] sm:grid-cols-[5.5rem_9rem_minmax(0,1fr)] sm:items-center",
                    judge.id === chosen && "bg-selected",
                  )}
                >
                  <span className="font-semibold">{judge.name}</span>
                  <span>
                    <VerdictMark verdict={verdict} />
                  </span>
                  <span>{rationale}</span>
                </li>
              );
            })}
          </ul>
        </div>
      </Settle>
    </Panel>
  );
}

const SCOPES = ["all", "disagreements"] as const;

export function EvaluationStudio({ runs }: { runs: [EvaluationRun, ...EvaluationRun[]] }) {
  const view = useView();
  const run = runs.find(({ id }) => id === view.search.get("run")) ?? runs[0];
  const scope = view.pick("cases", SCOPES);
  const cases = run.cases.filter((item) => scope === "all" || disagrees(run, item));
  const item = cases.find(({ id }) => id === view.search.get("case")) ?? cases[0];
  const criterion =
    run.criteria.find(({ id }) => id === view.search.get("criterion")) ??
    run.criteria[1] ??
    run.criteria[0];
  const judge =
    run.judges.find(({ id }) => id === view.search.get("judge")) ?? run.judges[1] ?? run.judges[0];
  const comparable = comparableRuns(runs, run);
  const left = runs.length - comparable.length;
  return (
    <>
      <div className="mb-4 flex flex-wrap items-end gap-x-6 gap-y-3">
        <FilterSelect
          label="Evaluation run"
          value={run.id}
          options={runs.map(({ id, rubric }) => ({ value: id, label: `${id}, ${rubric}` }))}
          onChange={(value) => {
            view.change({ run: value });
          }}
        />
        <FilterSelect
          label="Cases"
          value={scope}
          options={[
            { value: "all", label: "Every case" },
            { value: "disagreements", label: "Where the judges disagree" },
          ]}
          onChange={(value) => {
            view.change({ cases: value, case: null });
          }}
        />
        {[
          ["Dataset", run.dataset],
          ["Rubric", run.rubric],
        ].map(([label, value]) => (
          <p key={label}>
            <span className="text-ink-secondary mb-1 block text-xs font-medium">{label}</span>
            <span className="flex min-h-9 items-center font-medium">{value}</span>
          </p>
        ))}
      </div>
      <div className="grid gap-4 xl:grid-cols-12">
        <Panel
          title="Judge comparison"
          badge={<FixtureBadge />}
          description="Agreement is over the cases that a person labelled, and an abstention does not agree."
          className="xl:col-span-7"
        >
          <JudgeTable judges={run.judges} />
        </Panel>
        <Panel
          title="Agreement and latency"
          badge={<FixtureBadge>Illustrative</FixtureBadge>}
          className="xl:col-span-5"
        >
          <JudgeScatter
            label="Agreement and p95 latency of each judge"
            title="p95 (ms)"
            runs={[run]}
            of={({ p95 }) => p95}
            format={String}
            logarithmic
          />
        </Panel>
        <div className="grid min-w-0 content-start gap-4 xl:col-span-7">
          <Panel
            title="Evaluation matrix"
            badge={<FixtureBadge>Illustrative</FixtureBadge>}
            description="Choose a result to see the case and the reason."
          >
            {item ? (
              <CriteriaMatrix
                run={run}
                item={item}
                criterion={criterion.id}
                judge={judge.id}
                onSelect={(nextCriterion, nextJudge) => {
                  view.change({ criterion: nextCriterion, judge: nextJudge });
                }}
              />
            ) : (
              <EmptyState title="The judges agree in every case">
                <p>Choose every case to see them.</p>
              </EmptyState>
            )}
          </Panel>
          <Panel
            title="Agreement and cost"
            badge={<FixtureBadge>Illustrative</FixtureBadge>}
            description={`${comparable.length} runs with the same dataset and rubric.${
              left > 0 ? ` ${left} with another rubric stay out.` : ""
            }`}
          >
            <JudgeScatter
              label="Agreement and cost of each judge, by run"
              title="Cost of 1,000 cases, simulated"
              runs={comparable}
              of={({ costPerThousand }) => costPerThousand}
              format={(value) => formatFixed(value, 2)}
            />
          </Panel>
        </div>
        {item && (
          <CaseInspector
            run={run}
            item={item}
            criterion={criterion}
            judge={judge.id}
            position={cases.indexOf(item)}
            total={cases.length}
            onMove={(step) => {
              view.change({ case: cases[cases.indexOf(item) + step]?.id ?? item.id });
            }}
          />
        )}
      </div>
    </>
  );
}
