import { ArrowRight, TriangleAlert } from "lucide-react";
import { IS_REAL_BUILD, useDesignFixture } from "@/components/data/design-profile";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { EmptyState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";

export function IncidentActivity() {
  const fixture = useDesignFixture();
  const incident = IS_REAL_BUILD ? undefined : fixture?.incident;
  return (
    <Panel
      title="Incident activity"
      badge={incident && <FixtureBadge>Illustrative</FixtureBadge>}
      action={
        <TextLink to="/incidents" className="inline-flex items-center gap-1.5">
          View incidents
          <ArrowRight className="size-4" aria-hidden />
        </TextLink>
      }
      className="lg:col-span-5"
    >
      {incident ? (
        <div className="flex items-center gap-4">
          <span className="bg-rose-soft text-rose flex size-12 shrink-0 items-center justify-center rounded-lg">
            <TriangleAlert className="size-6" aria-hidden />
          </span>
          <div className="min-w-0">
            <TextLink to={`/incidents/${incident.id}`} className="font-medium">
              {incident.title}
            </TextLink>
            <p className="text-ink-secondary mt-1 text-[0.8125rem]">{incident.detail}</p>
          </div>
        </div>
      ) : (
        <EmptyState title="No incident was recorded">
          <p>Nothing watches the platform yet, so this does not mean that nothing failed.</p>
        </EmptyState>
      )}
    </Panel>
  );
}
