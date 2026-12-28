import { FixtureBadge } from "@/components/data/fixture-badge";
import { Badge } from "@/components/ui/badge";
import { Panel } from "@/components/ui/panel";
import { cn } from "@/lib/cn";
import {
  durationOf,
  formatDuration,
  KINDS,
  spanLength,
  STATES,
  type Step,
  type StepKind,
} from "./investigation";

const COLUMNS =
  "grid w-full grid-cols-[1.5rem_minmax(0,1fr)_5.5rem] items-center gap-x-3 md:grid-cols-[1.5rem_9.5rem_8rem_5.5rem_minmax(0,1fr)]";

/** Each bar starts and ends where the span did, so the steps that ran together overlap. */
export function TraceWaterfall({
  steps,
  selected,
  onSelect,
}: {
  steps: Step[];
  selected: string;
  onSelect: (id: string) => void;
}) {
  const total = durationOf(steps);
  const seconds = Array.from({ length: Math.floor(total / 1000) + 1 }, (_, second) => second);
  const at = (milliseconds: number) => `${(milliseconds / total) * 100}%`;
  const kinds = [...new Set(steps.map(({ kind }) => kind))];
  return (
    <Panel
      title="Trace waterfall"
      badge={<FixtureBadge />}
      description="When each step started and ended. Choose one to inspect it."
      action={<Badge tone="accent">Total {formatDuration(total)}</Badge>}
    >
      <ul className="mb-3 flex flex-wrap gap-x-5 gap-y-1.5 text-xs md:justify-end">
        {kinds.map((kind: StepKind) => (
          <li key={kind} className="flex items-center gap-2">
            <span aria-hidden className={cn("size-3 rounded", KINDS[kind].bar)} />
            {KINDS[kind].label}
          </li>
        ))}
      </ul>
      <div aria-hidden className={cn(COLUMNS, "text-ink-secondary px-2 pb-1 text-xs font-medium")}>
        <span>#</span>
        <span>Step</span>
        <span className="hidden md:block">Tool</span>
        <span className="text-right">Duration</span>
        <span className="relative hidden h-4 md:block">
          {seconds.map((second) => (
            <span
              key={second}
              className="absolute -translate-x-1/2 first:translate-x-0"
              style={{ left: at(second * 1000) }}
            >
              {second} s
            </span>
          ))}
        </span>
      </div>
      <ol className="divide-grid border-grid divide-y border-t">
        {steps.map((step, index) => (
          <li key={step.id}>
            <button
              type="button"
              aria-pressed={step.id === selected}
              className={cn(
                COLUMNS,
                "hover:bg-subtle aria-pressed:bg-selected min-h-10 cursor-pointer px-2 text-left text-[0.8125rem] -outline-offset-2 md:min-h-8",
              )}
              onClick={() => {
                onSelect(step.id);
              }}
            >
              <span className="text-ink-secondary tabular-nums">{index + 1}</span>
              <span>
                {step.name}
                {step.state === "failed" && (
                  <span className="text-blocked font-medium"> {STATES.failed.label}</span>
                )}
              </span>
              <span className="hidden truncate font-mono text-xs md:block">
                {step.tool ?? "None"}
              </span>
              <span className="text-right tabular-nums">{spanLength(step)}</span>
              <span
                aria-hidden
                className="relative col-span-3 h-5 md:col-span-1"
                style={{
                  backgroundImage:
                    "linear-gradient(to right, var(--color-grid) 1px, transparent 1px)",
                  backgroundSize: `${at(1000)} 100%`,
                }}
              >
                {step.span && (
                  <span
                    className={cn("absolute inset-y-1 min-w-1 rounded", KINDS[step.kind].bar)}
                    style={{
                      left: at(step.span.start),
                      width: at(step.span.end - step.span.start),
                    }}
                  />
                )}
              </span>
            </button>
          </li>
        ))}
      </ol>
    </Panel>
  );
}
