import {
  CartesianGrid,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AXIS_TEXT, axisTitle, ChartFrame, ChartTooltip } from "@/components/charts/chart-frame";
import { formatShare } from "@/lib/format";
import type { EvaluationRun, Judge } from "./results";

const JUDGE_COLORS = [
  "var(--color-series-third)",
  "var(--color-series-other)",
  "var(--color-rose)",
  "var(--color-series)",
];
const SHAPES = ["circle", "square", "triangle", "diamond"] as const;

type Measured = NonNullable<Judge["measured"]>;

interface JudgePoint {
  run: string;
  x: number;
  y: number;
}

const agreement = ({ agreed, labelled }: Measured) => agreed / labelled;

/** Each mark is one judge in one recorded run. No line joins them, because nothing is between them. */
export function JudgeScatter({
  label,
  title,
  runs,
  of,
  format,
  logarithmic = false,
}: {
  label: string;
  title: string;
  runs: EvaluationRun[];
  of: (measured: Measured) => number;
  format: (value: number) => string;
  logarithmic?: boolean;
}) {
  const judges = (runs[0]?.judges ?? []).map((judge, index) => ({
    name: judge.name,
    color: JUDGE_COLORS[index] ?? "var(--color-series)",
    shape: SHAPES[index] ?? "circle",
    points: runs.flatMap(({ id, judges: others }): JudgePoint[] => {
      const measured = others.find((other) => other.id === judge.id)?.measured;
      return measured ? [{ run: id, x: of(measured), y: agreement(measured) }] : [];
    }),
  }));
  return (
    <ChartFrame
      label={label}
      marks={judges.map(({ name, color }) => ({ label: name, color, area: true }))}
      values={{
        columns: ["Judge and run", title, "Agreement"],
        rows: judges.flatMap(({ name, points }) =>
          points.map((point): [string, ...string[]] => [
            `${name}, ${point.run}`,
            format(point.x),
            formatShare(point.y),
          ]),
        ),
      }}
    >
      <ResponsiveContainer width="100%" height={210}>
        <ScatterChart margin={{ top: 8, right: 16, bottom: 12, left: 4 }} aria-label={label}>
          <CartesianGrid stroke="var(--color-grid)" />
          <XAxis
            type="number"
            dataKey="x"
            {...(logarithmic
              ? { scale: "log" as const, domain: [1, 1000], ticks: [1, 10, 100, 1000] }
              : { domain: [0, "auto"] })}
            tick={AXIS_TEXT}
            tickFormatter={format}
            tickLine={false}
            height={40}
            label={axisTitle(title, "x")}
          />
          <YAxis
            type="number"
            dataKey="y"
            domain={[0.92, 1]}
            ticks={[0.92, 0.94, 0.96, 0.98, 1]}
            tick={AXIS_TEXT}
            tickFormatter={formatShare}
            tickLine={false}
            axisLine={false}
            width={68}
            label={axisTitle("Agreement", "left")}
          />
          <Tooltip
            isAnimationActive={false}
            cursor={{ stroke: "var(--color-link)", strokeDasharray: "4 3" }}
            content={({ active, payload }) => {
              const point = active ? (payload[0]?.payload as JudgePoint | undefined) : undefined;
              const judge = judges.find(({ points }) =>
                points.some((item) => item.run === point?.run && item.x === point.x),
              );
              if (!point || !judge) return null;
              return (
                <ChartTooltip
                  title={`${judge.name}, ${point.run}`}
                  rows={[
                    { label: title, value: format(point.x) },
                    { label: "Agreement", value: formatShare(point.y) },
                  ]}
                />
              );
            }}
          />
          {judges.map(({ name, color, shape, points }) => (
            <Scatter
              key={name}
              name={name}
              data={points}
              fill={color}
              shape={shape}
              isAnimationActive={false}
            />
          ))}
        </ScatterChart>
      </ResponsiveContainer>
    </ChartFrame>
  );
}
