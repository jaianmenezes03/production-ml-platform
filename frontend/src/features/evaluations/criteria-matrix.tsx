import { Badge } from "@/components/ui/badge";
import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import { cn } from "@/lib/cn";
import { overall, resultOf, VERDICTS, type EvaluationCase, type EvaluationRun } from "./results";
import { VerdictMark } from "./verdict-badge";

export function CriteriaMatrix({
  run,
  item,
  criterion: chosenCriterion,
  judge: chosenJudge,
  onSelect,
}: {
  run: EvaluationRun;
  item: EvaluationCase;
  criterion: string;
  judge: string;
  onSelect: (criterion: string, judge: string) => void;
}) {
  return (
    <Table label="Criteria by judge" className="[&_td]:px-1 [&_td]:py-1.5">
      <thead>
        <tr>
          <TableHead>Criterion</TableHead>
          {run.judges.map(({ id, name }) => (
            <TableHead key={id} className="text-center">
              {name}
            </TableHead>
          ))}
        </tr>
      </thead>
      <tbody>
        {run.criteria.map((criterion) => (
          <tr
            key={criterion.id}
            className={cn(criterion.id === chosenCriterion && "bg-selected/60")}
          >
            <TableRowHead className="min-w-36">
              {criterion.name}{" "}
              {criterion.hardGate && (
                <Badge tone="accent" className="ml-1">
                  Hard gate
                </Badge>
              )}
            </TableRowHead>
            {run.judges.map((judge) => {
              const { verdict } = resultOf(item, criterion.id, judge.id);
              const chosen = criterion.id === chosenCriterion && judge.id === chosenJudge;
              return (
                <TableCell key={judge.id}>
                  <button
                    type="button"
                    aria-pressed={chosen}
                    aria-label={`${criterion.name}, ${judge.name}, ${VERDICTS[verdict].label}`}
                    className="aria-pressed:ring-link block w-full cursor-pointer rounded-md aria-pressed:ring-2"
                    onClick={() => {
                      onSelect(criterion.id, judge.id);
                    }}
                  >
                    <VerdictMark verdict={verdict} className="w-full" />
                  </button>
                </TableCell>
              );
            })}
          </tr>
        ))}
        <tr className="bg-subtle">
          <TableRowHead>Whole case</TableRowHead>
          {run.judges.map((judge) => (
            <TableCell key={judge.id}>
              <VerdictMark
                verdict={overall(run, item, judge.id)}
                className="w-full font-semibold"
              />
            </TableCell>
          ))}
        </tr>
      </tbody>
    </Table>
  );
}
