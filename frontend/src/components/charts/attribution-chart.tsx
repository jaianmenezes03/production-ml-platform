import { cn } from "@/lib/cn";

export interface Contribution {
  feature: string;
  value: number;
}

const signed = (value: number) => `${value > 0 ? "+" : "−"}${Math.abs(value).toFixed(2)}`;

/** Bars from the same zero. The side and the sign say the direction, and the color repeats it. */
export function AttributionChart({
  contributions,
  unit,
}: {
  contributions: Contribution[];
  /** The scale of the explainer, such as log-odds. */
  unit: string;
}) {
  const largest = Math.max(...contributions.map(({ value }) => Math.abs(value)));
  // A round limit, the same on both sides.
  const limit = Math.ceil(largest * 5) / 5;
  const ticks = [-limit, 0, limit];
  const columns = "grid grid-cols-[minmax(6rem,11rem)_minmax(0,1fr)_3rem] items-center gap-x-3";
  return (
    <figure className="text-xs">
      <ul>
        {contributions.map(({ feature, value }) => {
          const width = `${(Math.abs(value) / limit) * 50}%`;
          return (
            <li key={feature} className={columns}>
              <span className="py-1 text-right">{feature}</span>
              <span aria-hidden className="border-grid relative h-full min-h-6 border-x">
                <span className="bg-ink-secondary absolute inset-y-0 left-1/2 w-px" />
                <span
                  className={cn(
                    "absolute inset-y-1 rounded-[3px]",
                    value > 0 ? "bg-series-other left-1/2" : "bg-series right-1/2",
                  )}
                  style={{ width }}
                />
              </span>
              <span className="text-right font-medium tabular-nums">{signed(value)}</span>
            </li>
          );
        })}
      </ul>
      <figcaption>
        <div aria-hidden className={cn(columns, "text-ink-secondary mt-1")}>
          <span />
          <span className="flex justify-between tabular-nums">
            {ticks.map((tick) => (
              <span key={tick} className="w-0 text-center whitespace-nowrap">
                <span className="inline-block -translate-x-1/2">
                  {tick === 0 ? "0" : signed(tick)}
                </span>
              </span>
            ))}
          </span>
        </div>
        <p className="text-ink-secondary mt-2 text-center">
          SHAP value, in {unit}. To the right of zero it increases the risk, to the left it
          decreases it.
        </p>
      </figcaption>
    </figure>
  );
}
