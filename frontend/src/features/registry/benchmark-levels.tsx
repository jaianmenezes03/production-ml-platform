import { NotMeasured } from "@/components/data/metric-value";
import { UnavailableState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";
import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import { ExternalLink } from "@/components/ui/text-link";
import { SERVING_PLAN_URL } from "@/lib/links";

/** The benchmarks of the plan of Phase 4. A result only comes from their files. */
const LEVELS = [
  {
    name: "Level 1, model",
    task: "Phase 4, task 5",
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
    <div className="space-y-5">
      <Panel title="Results">
        <UnavailableState title="No benchmark was recorded yet" phase="Phase 4, task 5">
          <p>
            The time, the throughput and the use of CPU and memory come from files that the
            benchmarks write. None of them exists yet, so no number is shown.
          </p>
          <p>
            <ExternalLink href={SERVING_PLAN_URL}>Plan of Phase 4</ExternalLink>
          </p>
        </UnavailableState>
      </Panel>
      <Panel title="Planned levels">
        <Table label="Planned levels">
          <thead>
            <tr>
              <TableHead>Level</TableHead>
              <TableHead>What it covers</TableHead>
              <TableHead>Prerequisite</TableHead>
              <TableHead>Result</TableHead>
            </tr>
          </thead>
          <tbody>
            {LEVELS.map(({ name, task, covers }) => (
              <tr key={name}>
                <TableRowHead className="whitespace-nowrap">{name}</TableRowHead>
                <TableCell className="min-w-56">{covers}</TableCell>
                <TableCell className="whitespace-nowrap">{task}</TableCell>
                <TableCell className="whitespace-nowrap">
                  <NotMeasured />
                </TableCell>
              </tr>
            ))}
          </tbody>
        </Table>
      </Panel>
    </div>
  );
}
