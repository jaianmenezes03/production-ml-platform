import { AttributionChart } from "@/components/charts/attribution-chart";
import { IS_REAL_BUILD, useDesignFixture } from "@/components/data/design-profile";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { EmptyState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";

/** The contract of the service has no explanation, so only the design profile can draw one. */
export function Explanation({ answered }: { answered: boolean }) {
  const fixture = useDesignFixture();
  const contributions = IS_REAL_BUILD ? undefined : fixture?.contributions;
  return (
    <Panel
      title="Feature attribution"
      badge={contributions && <FixtureBadge>Illustrative attribution</FixtureBadge>}
      description="How much each feature moved the score. It is not a cause."
    >
      {contributions && answered ? (
        <AttributionChart contributions={contributions} unit="log-odds" />
      ) : (
        <EmptyState
          title={contributions ? "There is no score to explain" : "The service explains no score"}
        >
          <p>
            {contributions
              ? "Run a prediction first."
              : "Its contract has the score and the decision, without the part of each feature. No phase of the roadmap has this yet."}
          </p>
        </EmptyState>
      )}
    </Panel>
  );
}
