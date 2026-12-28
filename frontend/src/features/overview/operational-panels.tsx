import { UnavailableState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";
import type { History } from "@/evidence/schema";
import { findChampion } from "@/evidence/select";
import { formatInstant, shortId } from "@/lib/format";

export function OperationalPanels({ history }: { history: History }) {
  const champion = findChampion(history);
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Panel title="Replay activity" description="Operational decisions over time.">
        <UnavailableState title="No replay is shown here" phase="Phase 6">
          <p>
            A decision chart needs observations from a running service. The historical results above
            are records of finished runs.
          </p>
        </UnavailableState>
      </Panel>
      <Panel title="Decision mix" description="Share of approve, review and decline.">
        <UnavailableState title="No live decision mix" phase="Phase 6">
          <p>
            The frozen test records reviews and declined good transactions. It does not record a
            live mix of approve, review and decline.
          </p>
        </UnavailableState>
      </Panel>
      <Panel title="Incident activity">
        <UnavailableState title="No incident was recorded" phase="the reliability extension">
          <p>
            Open incidents will appear here when the reliability extension records them.{" "}
            <TextLink to="/incidents">Go to Incidents</TextLink>
          </p>
        </UnavailableState>
      </Panel>
      <Panel title="Platform provenance">
        <dl className="grid gap-4 sm:grid-cols-3">
          <div>
            <dt className="text-ink-secondary text-xs">Environment</dt>
            <dd className="mt-1 font-medium">Local</dd>
          </div>
          <div>
            <dt className="text-ink-secondary text-xs">Registry</dt>
            <dd className="mt-1 font-medium">{history.model_name}</dd>
          </div>
          <div>
            <dt className="text-ink-secondary text-xs">Champion</dt>
            <dd className="mt-1 font-medium">
              {champion ? `Version ${champion.version.version}` : "None"}
            </dd>
          </div>
          <div>
            <dt className="text-ink-secondary text-xs">Newest record</dt>
            <dd className="mt-1 font-mono text-xs">{formatInstant(history.newest_record_at)}</dd>
          </div>
          <div>
            <dt className="text-ink-secondary text-xs">Champion run</dt>
            <dd className="mt-1 font-mono text-xs">
              {champion ? shortId(champion.run.run_id) : "None"}
            </dd>
          </div>
          <div>
            <dt className="text-ink-secondary text-xs">Served version</dt>
            <dd className="text-ink-secondary mt-1">Not available, arrives with Phase 5</dd>
          </div>
        </dl>
      </Panel>
    </div>
  );
}
