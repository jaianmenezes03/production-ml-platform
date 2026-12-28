import { ChevronDown, CircleCheck, CircleX, TriangleAlert } from "lucide-react";
import { EmptyState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";
import type { Attempt } from "@/evidence/schema";
import { gateTitle } from "./gates";
import { finishedReport, GateBadge } from "./result-badge";

/** The recorded gates of the challenger. Each one opens to the reason that was saved with it. */
export function PromotionChecks({
  attempt,
  version,
}: {
  attempt: Attempt | undefined;
  version: number;
}) {
  const report = attempt && finishedReport(attempt);
  const blocked = report?.gates.filter(({ passed }) => !passed) ?? [];
  return (
    <Panel
      title="Promotion checks"
      description={`The recorded gates of version ${version}.`}
      action={
        attempt && (
          <TextLink to={`/models/attempts/${attempt.attempt_id}`}>Values and limits</TextLink>
        )
      }
      className="lg:col-span-4"
    >
      {report ? (
        <>
          <ul className="divide-grid divide-y">
            {report.gates.map(({ gate, passed, reason }) => {
              const Icon = passed ? CircleCheck : CircleX;
              return (
                <li key={gate}>
                  <details className="group">
                    <summary className="flex cursor-pointer list-none items-center gap-2.5 py-2 text-[0.8125rem]">
                      <Icon
                        className={`size-4 shrink-0 ${passed ? "text-passed" : "text-blocked"}`}
                        aria-hidden
                      />
                      <span className="min-w-0 flex-1">{gateTitle(gate)}</span>
                      <GateBadge passed={passed} />
                      <ChevronDown
                        className="text-ink-secondary size-4 shrink-0 group-open:rotate-180"
                        aria-hidden
                      />
                    </summary>
                    <p className="text-ink-secondary pb-2.5 pl-6.5 text-[0.8125rem]">{reason}</p>
                  </details>
                </li>
              );
            })}
          </ul>
          {blocked.length > 0 && (
            <p className="bg-rose-soft text-rose mt-3 flex items-center gap-2.5 rounded-lg px-3 py-2.5 text-[0.8125rem]">
              <TriangleAlert className="size-4 shrink-0" aria-hidden />
              <span>
                <strong className="font-semibold">Not promoted.</strong> {blocked.length} of{" "}
                {report.gates.length} gates blocked it.
              </span>
            </p>
          )}
        </>
      ) : (
        <EmptyState title="There are no gates to show">
          <p>No attempt to promote this version has a result.</p>
        </EmptyState>
      )}
    </Panel>
  );
}
