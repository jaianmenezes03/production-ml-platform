import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { formatCount } from "@/lib/format";
import { AXIS_TEXT, axisTitle, ChartFrame, ChartTooltip } from "./chart-frame";
import { DECISION_SERIES } from "./decision-series";

export interface ReplayPoint {
  /** Hour and minute of the event. */
  time: string;
  approve: number;
  review: number;
  decline: number;
}

export default function ReplayChart({ points }: { points: ReplayPoint[] }) {
  const label = "Decisions of the replay, by minute";
  return (
    <ChartFrame
      label={label}
      marks={DECISION_SERIES.map(({ label: name, color }) => ({ label: name, color, area: true }))}
      values={{
        columns: ["Event time", "Approve", "Review", "Decline"],
        rows: points.map(({ time, ...counts }) => [
          time,
          ...DECISION_SERIES.map(({ key }) => formatCount(counts[key])),
        ]),
      }}
    >
      <ResponsiveContainer width="100%" height={220}>
        <AreaChart
          data={points}
          margin={{ top: 8, right: 12, bottom: 0, left: 4 }}
          aria-label={label}
        >
          <CartesianGrid stroke="var(--color-grid)" />
          <XAxis dataKey="time" tick={AXIS_TEXT} tickLine={false} minTickGap={48} />
          <YAxis
            tick={AXIS_TEXT}
            tickFormatter={formatCount}
            tickLine={false}
            axisLine={false}
            width={68}
            label={axisTitle("Decisions", "left")}
          />
          <Tooltip
            isAnimationActive={false}
            cursor={{ stroke: "var(--color-link)", strokeDasharray: "4 3" }}
            content={({ active, label: time }) => {
              const point = active ? points.find((item) => item.time === time) : undefined;
              if (!point) return null;
              return (
                <ChartTooltip
                  title={point.time}
                  rows={[
                    ...DECISION_SERIES.map(({ key, label: name, color }) => ({
                      label: name,
                      value: formatCount(point[key]),
                      color,
                    })),
                    {
                      label: "Total",
                      value: formatCount(point.approve + point.review + point.decline),
                    },
                  ]}
                />
              );
            }}
          />
          {DECISION_SERIES.map(({ key, label: name, color, soft }) => (
            <Area
              key={key}
              dataKey={key}
              name={name}
              stackId="decisions"
              type="linear"
              stroke={color}
              strokeWidth={2}
              fill={soft}
              fillOpacity={0.55}
              isAnimationActive={false}
            />
          ))}
        </AreaChart>
      </ResponsiveContainer>
    </ChartFrame>
  );
}
