import { NotMeasured } from "@/components/data/metric-value";
import { Panel } from "@/components/ui/panel";
import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import { ExternalLink } from "@/components/ui/text-link";
import { SERVING_PLAN_URL } from "@/lib/links";

/** The benchmarks of the plan of Phase 4. A result only comes from their files. */
const LEVELS = [
  {
    name: "Level 1, model",
    task: "Phase 4, task 5",
    measured: true,
    covers: "Only the model, inside the image of the service",
  },
  {
    name: "Level 2, service",
    task: "Phase 4, task 6",
    covers: "The API, with the validation, the features, the score and the decision",
  },
  {
    name: "Level 3, cluster",
    task: "Phase 4, task 9",
    covers: "The service under load, with more pods and with pods being replaced",
  },
];

export function BenchmarkLevels() {
  return (
    <Panel
      className="lg:col-span-12"
      title="Levels of the benchmarks"
      description={<ExternalLink href={SERVING_PLAN_URL}>Plan of Phase 4</ExternalLink>}
    >
      <Table label="Levels of the benchmarks">
        <thead>
          <tr>
            <TableHead>Level</TableHead>
            <TableHead>What it covers</TableHead>
            <TableHead>Task</TableHead>
            <TableHead>Result</TableHead>
          </tr>
        </thead>
        <tbody>
          {LEVELS.map(({ name, task, covers, measured }) => (
            <tr key={name}>
              <TableRowHead className="whitespace-nowrap">{name}</TableRowHead>
              <TableCell className="min-w-56">{covers}</TableCell>
              <TableCell className="whitespace-nowrap">{task}</TableCell>
              <TableCell className="whitespace-nowrap">
                {measured ? "Measured, on this page" : <NotMeasured />}
              </TableCell>
            </tr>
          ))}
        </tbody>
      </Table>
    </Panel>
  );
}
