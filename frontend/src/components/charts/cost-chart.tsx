import type { KeyboardEvent } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { formatCost } from "@/lib/format";

const ROW = 30;
const AXIS = 32;
const TEXT = { fill: "var(--color-ink-secondary)", fontSize: 12 };

export interface CostBar {
  name: string;
  cost: number;
  /** The bar that the others are compared with. */
  main: boolean;
  /** Recorded values that explain the cost, already formatted. */
  details: { label: string; value: string }[];
}

function CostDetails({ bar }: { bar: CostBar }) {
  return (
    <div
      role="status"
      className="border-grid bg-panel shadow-raised max-w-64 rounded-md border px-3 py-2 text-xs"
    >
      <p className="font-medium whitespace-normal">{bar.name}</p>
      <dl className="mt-1.5 space-y-1">
        {[{ label: "Simulated cost", value: formatCost(bar.cost) }, ...bar.details].map(
          ({ label, value }) => (
            <div key={label} className="flex justify-between gap-6">
              <dt className="text-ink-secondary">{label}</dt>
              <dd className="font-mono font-medium tabular-nums">{value}</dd>
            </div>
          ),
        )}
      </dl>
    </div>
  );
}

// With bars from left to right, Recharts goes forward with the left arrow and back with the right.
const ARROWS: Record<string, string> = {
  ArrowDown: "ArrowLeft",
  ArrowRight: "ArrowLeft",
  ArrowUp: "ArrowRight",
  ArrowLeft: "ArrowRight",
};

function followTheBars(event: KeyboardEvent) {
  const key = ARROWS[event.key];
  // The event sent below also comes back here.
  if (key === undefined || !event.isTrusted) return;
  event.preventDefault();
  event.stopPropagation();
  event.target.dispatchEvent(new window.KeyboardEvent("keydown", { key, bubbles: true }));
}

/**
 * The page also needs a table with the same values, because a bar cannot be read exactly. With the
 * focus on the chart, the arrows go from bar to bar.
 */
export function CostChart({ bars, label }: { bars: CostBar[]; label: string }) {
  const rows = bars.map((bar) => ({
    ...bar,
    fill: bar.main ? "var(--color-series)" : "var(--color-chart-reference)",
  }));
  return (
    <figure onKeyDownCapture={followTheBars}>
      <ResponsiveContainer width="100%" height={bars.length * ROW + AXIS}>
        <BarChart
          layout="vertical"
          data={rows}
          margin={{ top: 0, right: 16, bottom: 0, left: 0 }}
          aria-label={label}
        >
          <CartesianGrid horizontal={false} stroke="var(--color-grid)" />
          <XAxis
            type="number"
            tick={TEXT}
            tickFormatter={formatCost}
            tickCount={4}
            axisLine={false}
            tickLine={false}
          />
          <YAxis
            type="category"
            dataKey="name"
            width={150}
            interval={0}
            tick={TEXT}
            axisLine={false}
            tickLine={false}
          />
          <Tooltip
            cursor={{ fill: "var(--color-subtle)", stroke: "none" }}
            isAnimationActive={false}
            content={({ active, label: name }) => {
              const bar = active ? bars.find((item) => item.name === name) : undefined;
              return bar ? <CostDetails bar={bar} /> : null;
            }}
          />
          <Bar dataKey="cost" barSize={12} radius={[0, 4, 4, 0]} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </figure>
  );
}
