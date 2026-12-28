import type { Decision, PredictionAnswer } from "@/api/contract";
import { cn } from "@/lib/cn";
import { formatThreshold } from "@/lib/format";

interface Band {
  decision: Decision;
  label: string;
  from: number;
  to: number;
}

const LOOK: Record<Decision, { surface: string; line: string }> = {
  approve: { surface: "bg-selected", line: "bg-series" },
  review: { surface: "bg-rose-soft", line: "bg-series-other" },
  decline: { surface: "bg-series-other-soft", line: "bg-rose" },
};

/** The bands of the answer. A threshold that is off has no band. */
export function bandsOf({ review, decline }: PredictionAnswer["thresholds"]): Band[] {
  const starts = [
    { decision: "approve" as const, label: "To approve", from: 0 },
    ...(review === null ? [] : [{ decision: "review" as const, label: "To review", from: review }]),
    ...(decline === null
      ? []
      : [{ decision: "decline" as const, label: "To decline", from: decline }]),
  ];
  return starts
    .map((start, index) => ({ ...start, to: starts[index + 1]?.from ?? 1 }))
    .filter(({ from, to }) => from < to);
}

/**
 * Where the score stands between the thresholds of the answer. The bands have the same width,
 * because the first ones would be too thin to see. The exact values are in text beside it.
 */
export function ScoreScale({
  score,
  thresholds,
}: {
  score: number;
  thresholds: PredictionAnswer["thresholds"];
}) {
  const bands = bandsOf(thresholds);
  const last = bands.length - 1;
  return (
    <div aria-hidden className="min-w-0 flex-1 basis-72">
      <div className="flex overflow-hidden rounded-lg text-center text-xs">
        {bands.map(({ decision, label, from, to }, index) => {
          const inside = score >= from && (score < to || index === last);
          return (
            <div key={decision} className={cn("min-w-0 flex-1 pt-2 pb-3", LOOK[decision].surface)}>
              <p className="font-medium">{label}</p>
              <p className="tabular-nums">
                {formatThreshold(from)} to {formatThreshold(to)}
              </p>
              <div className={cn("relative mt-2 h-1", LOOK[decision].line)}>
                {inside && (
                  <span
                    className={cn(
                      "border-panel absolute top-1/2 size-3.5 -translate-1/2 rounded-full border-2",
                      LOOK[decision].line,
                    )}
                    style={{ left: `${((score - from) / (to - from)) * 100}%` }}
                  />
                )}
              </div>
            </div>
          );
        })}
      </div>
      <p className="text-ink-secondary mt-1 text-right text-xs">Each band has its own scale</p>
    </div>
  );
}
