import { FileText } from "lucide-react";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { Settle } from "@/components/motion";
import { Badge } from "@/components/ui/badge";
import { Panel } from "@/components/ui/panel";
import { formatFixed } from "@/lib/format";
import { KINDS, spanLength, STATES, type Source, type Step } from "./investigation";

export function SourceCard({ source, from }: { source: Source; from?: string }) {
  return (
    <details className="group border-grid rounded-lg border">
      <summary className="flex min-h-10 cursor-pointer list-none items-center gap-2.5 px-3 py-2 text-[0.8125rem]">
        <FileText className="text-link size-4 shrink-0" aria-hidden />
        <span className="min-w-0 flex-1 font-medium">{source.title}</span>
        <Badge tone={source.verified ? "passed" : "attention"}>
          {source.verified ? "Source verified" : "Not verified"}
        </Badge>
      </summary>
      <div className="border-grid border-t px-3 py-2.5 text-[0.8125rem]">
        <p className="border-series-soft border-l-2 pl-3">{source.excerpt}</p>
        <p className="text-ink-secondary mt-2 text-xs">
          {from && `${from}. `}Rank {source.rank}, cosine similarity{" "}
          {formatFixed(source.similarity, 2)}, which is not a probability.
        </p>
      </div>
    </details>
  );
}

/** What was recorded for the chosen step. It has no confidence, because none was recorded. */
export function StepInspector({ step }: { step: Step }) {
  const { label, tone } = STATES[step.state];
  return (
    <Panel
      title={step.name}
      badge={<Badge tone="accent">Selected step</Badge>}
      description={`${KINDS[step.kind].label}, ${spanLength(step).toLowerCase()}`}
      action={<Badge tone={tone}>{label}</Badge>}
    >
      <div aria-live="polite">
        <Settle key={step.id} className="space-y-4">
          <div>
            <h3 className="font-semibold">Summary</h3>
            <p className="mt-1">{step.summary}</p>
          </div>
          <dl className="divide-grid border-grid divide-y border-y text-[0.8125rem]">
            {[
              { label: "Execution", value: step.id },
              { label: "Tool", value: step.tool ?? "None" },
              ...step.fields,
            ].map((field) => (
              <div key={field.label} className="flex justify-between gap-4 py-2">
                <dt className="text-ink-secondary shrink-0">{field.label}</dt>
                <dd className="text-right break-words">{field.value}</dd>
              </div>
            ))}
          </dl>
          <div>
            <h3 className="mb-2 font-semibold">Sources ({step.sources.length})</h3>
            {step.sources.length === 0 ? (
              <p className="text-ink-secondary text-[0.8125rem]">This step retrieved nothing.</p>
            ) : (
              <div className="space-y-2">
                {step.sources.map((source) => (
                  <SourceCard key={source.id} source={source} />
                ))}
              </div>
            )}
          </div>
          <FixtureBadge />
        </Settle>
      </div>
    </Panel>
  );
}
