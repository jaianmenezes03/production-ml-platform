import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { formatCount, formatShare } from "@/lib/format";
import { AXIS_TEXT, axisTitle, ChartFrame, ChartTooltip } from "./chart-frame";

export interface Bin {
  /** The range or the category, already written. */
  label: string;
  reference: number;
  current: number;
}

const total = (bins: Bin[], key: "reference" | "current") =>
  bins.reduce((sum, bin) => sum + bin[key], 0);

/** Both samples use the same bins, so the two shapes can be compared. */
export function HistogramChart({
  label,
  unit,
  bins,
}: {
  label: string;
  unit: string;
  bins: Bin[];
}) {
  const samples = [
    {
      key: "reference",
      name: `Reference, n = ${formatCount(total(bins, "reference"))}`,
      color: "var(--color-series)",
      soft: "var(--color-series-soft)",
      size: total(bins, "reference"),
    },
    {
      key: "current",
      name: `Current, n = ${formatCount(total(bins, "current"))}`,
      color: "var(--color-series-other)",
      soft: "var(--color-series-other-soft)",
      size: total(bins, "current"),
    },
  ] as const;
  return (
    <ChartFrame
      label={label}
      marks={samples.map(({ name, color }) => ({ label: name, color, area: true }))}
      values={{
        columns: [unit, "Reference", "Current"],
        rows: bins.map((bin) => [bin.label, formatCount(bin.reference), formatCount(bin.current)]),
      }}
    >
      <ResponsiveContainer width="100%" height={430}>
        <AreaChart
          data={bins}
          margin={{ top: 8, right: 12, bottom: 12, left: 4 }}
          aria-label={label}
        >
          <CartesianGrid stroke="var(--color-grid)" />
          <XAxis
            dataKey="label"
            tick={AXIS_TEXT}
            tickLine={false}
            minTickGap={24}
            height={40}
            label={axisTitle(unit, "x")}
          />
          <YAxis
            tick={AXIS_TEXT}
            tickFormatter={formatCount}
            tickLine={false}
            axisLine={false}
            width={68}
            label={axisTitle("Transactions", "left")}
          />
          <Tooltip
            isAnimationActive={false}
            cursor={{ stroke: "var(--color-link)", strokeDasharray: "4 3" }}
            content={({ active, label: name }) => {
              const bin = active ? bins.find((item) => item.label === name) : undefined;
              if (!bin) return null;
              return (
                <ChartTooltip
                  title={`${unit} ${bin.label}`}
                  rows={samples.map(({ key, color, size }) => ({
                    label: key === "reference" ? "Reference" : "Current",
                    value: `${formatCount(bin[key])} (${formatShare(bin[key] / size)})`,
                    color,
                  }))}
                />
              );
            }}
          />
          {samples.map(({ key, name, color, soft }) => (
            <Area
              key={key}
              dataKey={key}
              name={name}
              type="step"
              stroke={color}
              strokeWidth={2}
              fill={soft}
              fillOpacity={0.5}
              isAnimationActive={false}
            />
          ))}
        </AreaChart>
      </ResponsiveContainer>
    </ChartFrame>
  );
}
