import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { formatCost } from "@/lib/format";

const ROW = 32;
const AXIS = 32;
const TEXT = { fill: "var(--color-ink-secondary)", fontSize: 12 };

export interface CostBar {
  name: string;
  cost: number;
}

/** The page also needs a table with the same values, because a bar cannot be read exactly. */
export function CostChart({ bars, label }: { bars: CostBar[]; label: string }) {
  return (
    <figure role="img" aria-label={label}>
      <ResponsiveContainer width="100%" height={bars.length * ROW + AXIS}>
        <BarChart
          layout="vertical"
          data={bars}
          margin={{ top: 0, right: 16, bottom: 0, left: 0 }}
          accessibilityLayer={false}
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
            cursor={{ fill: "var(--color-page)" }}
            formatter={(value) => [formatCost(Number(value)), "Simulated cost"]}
            contentStyle={{ borderColor: "var(--color-grid)", borderRadius: 6 }}
            itemStyle={{ color: "var(--color-ink)" }}
          />
          <Bar
            dataKey="cost"
            fill="var(--color-series)"
            barSize={14}
            radius={[0, 4, 4, 0]}
            isAnimationActive={false}
          />
        </BarChart>
      </ResponsiveContainer>
    </figure>
  );
}
