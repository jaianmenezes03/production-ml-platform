import { FixtureBadge } from "@/components/data/fixture-badge";
import { EmptyState } from "@/components/feedback/states";
import { Badge } from "@/components/ui/badge";
import { FilterSelect } from "@/components/ui/filter-select";
import { Panel } from "@/components/ui/panel";
import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import { TextLink } from "@/components/ui/text-link";
import { useView } from "@/lib/use-view";
import { durationOf, formatDuration, type Incident } from "./investigation";

const FILTERS = ["all", "open", "closed"] as const;
const NAMES = { all: "Every incident", open: "Not closed", closed: "Closed" };

export function IncidentList({ incidents }: { incidents: Incident[] }) {
  const view = useView();
  const filter = view.pick("state", FILTERS);
  const found = incidents.filter(
    ({ state }) => filter === "all" || (state === "Closed") === (filter === "closed"),
  );
  return (
    <Panel
      title={`Incidents (${found.length})`}
      badge={<FixtureBadge />}
      action={
        <FilterSelect
          label="State"
          value={filter}
          options={FILTERS.map((value) => ({ value, label: NAMES[value] }))}
          onChange={(value) => {
            view.change({ state: value });
          }}
        />
      }
    >
      {found.length === 0 ? (
        <EmptyState title="No incident has this state">
          <p>Choose another state.</p>
        </EmptyState>
      ) : (
        <Table label="Incidents">
          <thead>
            <tr>
              <TableHead>Incident</TableHead>
              <TableHead>What happened</TableHead>
              <TableHead>Area</TableHead>
              <TableHead>Opened</TableHead>
              <TableHead numeric>Investigation</TableHead>
              <TableHead>State</TableHead>
            </tr>
          </thead>
          <tbody>
            {found.map(({ id, title, area, openedAt, state, steps, hypothesis }) => (
              <tr key={id}>
                <TableRowHead className="whitespace-nowrap">
                  <TextLink to={`/incidents/${id}`}>{id}</TextLink>
                </TableRowHead>
                <TableCell className="min-w-64">
                  {title}
                  <span className="text-ink-secondary block text-xs">{hypothesis}</span>
                </TableCell>
                <TableCell>{area}</TableCell>
                <TableCell className="whitespace-nowrap">{openedAt}</TableCell>
                <TableCell numeric>{formatDuration(durationOf(steps))}</TableCell>
                <TableCell>
                  <Badge tone={state === "Closed" ? "neutral" : "rose"}>{state}</Badge>
                </TableCell>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </Panel>
  );
}
