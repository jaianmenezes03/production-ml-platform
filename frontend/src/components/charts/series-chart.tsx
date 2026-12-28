import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceDot,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AXIS_TEXT, axisTitle, ChartFrame, ChartTooltip } from "./chart-frame";

export interface Point {
  x: number;
  y: number;
}

export interface Series {
  id: string;
  label: string;
  /** A color of the theme, such as `var(--color-series)`. */
  color: string;
  points: Point[];
  /** Holds its value until the next point, as a share of traffic does. */
  step?: boolean;
  /** Read on the right, where the axis has its own name. */
  right?: boolean;
}

export interface Axis {
  title: string;
  format: (value: number) => string;
  domain?: [number, number | "auto"];
  ticks?: number[];
}

const DASHES = [undefined, "7 3", "2 3"];
const toneColor = { accent: "var(--color-link)", rose: "var(--color-rose)" };

export interface SeriesChartProps {
  label: string;
  series: Series[];
  x: Axis;
  y: Axis;
  right?: Axis;
  height?: number;
  threshold?: { value: number; label: string };
  events?: { x: number; label: string; tone: keyof typeof toneColor }[];
  selected?: Point | undefined;
  /** The value of the axis where the reader clicked. */
  onSelect?: (x: number) => void;
}

/** Straight lines between recorded points. Nothing is smoothed, and each point has its mark. */
export function SeriesChart({
  label,
  series,
  x,
  y,
  right,
  height = 280,
  threshold,
  events = [],
  selected,
  onSelect,
}: SeriesChartProps) {
  const at = [...new Set(series.flatMap(({ points }) => points.map((point) => point.x)))].sort(
    (a, b) => a - b,
  );
  const middle = ((at[0] ?? 0) + (at.at(-1) ?? 0)) / 2;
  const valueAt = (item: Series, position: number) =>
    item.points.find((point) => point.x === position)?.y;
  const formatOf = (item: Series) => (item.right && right ? right.format : y.format);
  const rows = at.map((position) => ({
    x: position,
    values: series.map((item) => valueAt(item, position)),
  }));
  return (
    <ChartFrame
      label={label}
      marks={series.map((item, index) => ({
        label: item.label,
        color: item.color,
        dash: DASHES[index],
      }))}
      values={{
        columns: [x.title, ...series.map((item) => item.label)],
        rows: rows.map(({ x: position, values }) => [
          x.format(position),
          ...values.map((value, index) => {
            const item = series[index];
            return value === undefined || !item ? "Not measured" : formatOf(item)(value);
          }),
        ]),
      }}
    >
      <ResponsiveContainer width="100%" height={height}>
        <LineChart
          data={rows}
          margin={{ top: 16, right: 12, bottom: 12, left: 4 }}
          aria-label={label}
          {...(onSelect && {
            className: "cursor-pointer",
            onClick: ({ activeLabel }: { activeLabel?: string | number | undefined }) => {
              if (activeLabel !== undefined) onSelect(Number(activeLabel));
            },
          })}
        >
          <CartesianGrid stroke="var(--color-grid)" />
          <XAxis
            type="number"
            dataKey="x"
            domain={x.domain ?? ["dataMin", "dataMax"]}
            {...(x.ticks && { ticks: x.ticks })}
            tick={AXIS_TEXT}
            tickFormatter={x.format}
            tickLine={false}
            minTickGap={16}
            height={40}
            label={axisTitle(x.title, "x")}
          />
          <YAxis
            yAxisId="left"
            domain={y.domain ?? [0, "auto"]}
            {...(y.ticks && { ticks: y.ticks })}
            tick={AXIS_TEXT}
            tickFormatter={y.format}
            tickLine={false}
            axisLine={false}
            width={68}
            label={axisTitle(y.title, "left")}
          />
          {right && (
            <YAxis
              yAxisId="right"
              orientation="right"
              domain={right.domain ?? [0, "auto"]}
              tick={AXIS_TEXT}
              tickFormatter={right.format}
              tickLine={false}
              axisLine={false}
              width={62}
              label={axisTitle(right.title, "right")}
            />
          )}
          <Tooltip
            isAnimationActive={false}
            cursor={{ stroke: "var(--color-link)", strokeDasharray: "4 3" }}
            content={({ active, label: position }) => {
              const row = active ? rows.find((item) => item.x === Number(position)) : undefined;
              if (!row) return null;
              return (
                <ChartTooltip
                  title={`${x.title} ${x.format(row.x)}`}
                  rows={series.flatMap((item, index) => {
                    const value = row.values[index];
                    return value === undefined
                      ? []
                      : [{ label: item.label, value: formatOf(item)(value), color: item.color }];
                  })}
                />
              );
            }}
          />
          {threshold && (
            <ReferenceLine
              yAxisId="left"
              y={threshold.value}
              stroke="var(--color-ink-secondary)"
              strokeDasharray="6 4"
              label={{
                value: threshold.label,
                position: "insideTopLeft",
                fill: "var(--color-ink)",
                fontSize: 12,
              }}
            />
          )}
          {events.map((event, index) => (
            <ReferenceLine
              key={event.label}
              yAxisId="left"
              x={event.x}
              stroke={toneColor[event.tone]}
              strokeDasharray="4 3"
              label={{
                value: event.label,
                // On the side with more room, and one below the other, so a phone can show them all.
                position: event.x < middle ? "insideTopLeft" : "insideTopRight",
                dy: index * 16,
                fill: toneColor[event.tone],
                fontSize: 12,
              }}
            />
          ))}
          {series.map((item, index) => (
            <Line
              key={item.id}
              yAxisId={item.right && right ? "right" : "left"}
              name={item.label}
              dataKey={(row: (typeof rows)[number]) => row.values[index]}
              type={item.step ? "stepAfter" : "linear"}
              stroke={item.color}
              strokeWidth={2}
              {...(DASHES[index] && { strokeDasharray: DASHES[index] })}
              dot={item.step ? false : { r: 2.5, fill: item.color, strokeDasharray: "none" }}
              connectNulls
              isAnimationActive={false}
            />
          ))}
          {selected && (
            <ReferenceDot
              yAxisId="left"
              x={selected.x}
              y={selected.y}
              r={7}
              fill="var(--color-link)"
              stroke="var(--color-panel)"
              strokeWidth={3}
            />
          )}
        </LineChart>
      </ResponsiveContainer>
    </ChartFrame>
  );
}
