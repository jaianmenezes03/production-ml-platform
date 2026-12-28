import { Box } from "lucide-react";
import type { ReactNode } from "react";
import { NotMeasured } from "@/components/data/metric-value";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";
import { modelLabel } from "@/evidence/labels";
import type { History } from "@/evidence/schema";
import type { ChampionRecord } from "@/evidence/select";
import { formatDay } from "@/lib/format";

export function PlatformProvenance({
  history,
  champion,
}: {
  history: History;
  champion: ChampionRecord | undefined;
}) {
  const period = champion?.run.evaluations.test?.split_period;
  const fields: [string, ReactNode][] = [
    ["Environment", "Local, simulated data"],
    ["Registry", history.model_name],
    [
      "Champion",
      champion ? (
        `${modelLabel(champion.run.model)} v${champion.version.version}`
      ) : (
        <NotMeasured>None</NotMeasured>
      ),
    ],
    [
      "Period of the test",
      period ? (
        `${formatDay(period.first_timestamp)} to ${formatDay(period.last_timestamp)}`
      ) : (
        <NotMeasured />
      ),
    ],
    ["Served version", <NotMeasured key="served">Not known, arrives with Phase 5</NotMeasured>],
    [
      "Service on this machine",
      <TextLink key="service" to="/playground">
        Ask it in the playground
      </TextLink>,
    ],
  ];
  return (
    <Panel
      title="Platform provenance"
      badge={<Box className="text-ink-secondary size-4" aria-hidden />}
      className="lg:col-span-7"
    >
      <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-3">
        {fields.map(([label, value]) => (
          <div key={label} className="sm:border-grid min-w-0 sm:border-l sm:pl-4">
            <dt className="text-ink-secondary text-xs">{label}</dt>
            <dd className="mt-0.5 font-medium">{value}</dd>
          </div>
        ))}
      </dl>
    </Panel>
  );
}
