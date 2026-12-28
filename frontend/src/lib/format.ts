/** Text for recorded values. Nothing here derives a new number. */

const LOCALE = "en-US";
const whole = new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 0 });
const plain = new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 20 });
const share = new Intl.NumberFormat(LOCALE, { style: "percent", maximumFractionDigits: 1 });

export interface Interval {
  estimate: number;
  lower: number;
  upper: number;
}

export type Threshold = number | "off";

export const formatCount = (value: number): string => whole.format(value);

/** Simulated costs have no currency. */
export const formatCost = (value: number): string => whole.format(value);

export const formatNumber = (value: number): string => plain.format(value);

export const formatShare = (value: number): string => share.format(value);

export const formatFixed = (value: number, digits: number): string => value.toFixed(digits);

export function formatRange({ lower, upper }: Interval, format: (value: number) => string): string {
  return `${format(lower)} to ${format(upper)}`;
}

export const formatThreshold = (value: Threshold): string =>
  value === "off" ? "Off" : value.toFixed(4);

/** MLflow times are recorded in UTC, and are shown in UTC for everyone. */
export const formatInstant = (value: string): string =>
  `${value.slice(0, 10)} ${value.slice(11, 16)} UTC`;

/** Times of the dataset have no time zone, so none is shown. */
export const formatDay = (value: string): string => value.slice(0, 10);

export const formatDatasetTime = (value: string): string => value.replace("T", " ");

/** How long the browser waited, which includes the network and the proxy. */
export const formatWait = (milliseconds: number): string => `${whole.format(milliseconds)} ms`;

export const shortId = (value: string): string => value.slice(0, 8);
