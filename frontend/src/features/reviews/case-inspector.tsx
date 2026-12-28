import {
  Clock,
  CreditCard,
  FileText,
  Flag,
  MapPin,
  Tag,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import { AttributionChart } from "@/components/charts/attribution-chart";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { Settle } from "@/components/motion";
import { Disclosure } from "@/components/ui/disclosure";
import { formatFixed, formatInstant } from "@/lib/format";
import type { ReviewCase, ReviewStatus } from "./cases";
import { StatusBadge } from "./queue-table";
import { ReviewDecision } from "./review-decision";

export function CaseInspector({
  item,
  onDecide,
}: {
  item: ReviewCase;
  onDecide: (status: Exclude<ReviewStatus, "waiting">, reason: string) => void;
}) {
  const figures = [
    ["Amount", formatFixed(item.amount, 2)],
    ["Score", formatFixed(item.score, 4)],
    ["Model decision", item.modelDecision],
  ] as const;
  const details: [LucideIcon, string, string][] = [
    [CreditCard, "Card", item.card],
    [Tag, "Category", item.category],
    [MapPin, "Distance to the merchant", item.distance],
    [Clock, "Time", formatInstant(item.at)],
  ];
  return (
    <section
      aria-label={`Case ${item.id}`}
      className="border-grid bg-panel shadow-card min-w-0 rounded-xl border"
    >
      <Settle className="divide-grid divide-y">
        <div className="flex flex-wrap items-center gap-3 px-4 py-3.5 sm:px-5">
          <h2 className="text-lg font-semibold tracking-tight">{item.id}</h2>
          <StatusBadge item={item} />
          <span className="ml-auto">
            <FixtureBadge />
          </span>
        </div>
        <dl className="divide-grid grid grid-cols-3 divide-x px-4 py-4 sm:px-5">
          {figures.map(([label, value]) => (
            <div key={label} className="px-3 first:pl-0 sm:px-5">
              <dt className="text-ink-secondary text-xs">{label}</dt>
              <dd className="mt-1 text-lg font-semibold tracking-tight tabular-nums sm:text-2xl">
                {value}
              </dd>
            </div>
          ))}
        </dl>
        <div className="px-4 py-4 sm:px-5">
          <h3 className="mb-3 font-semibold">Transaction details</h3>
          <dl className="grid gap-x-8 gap-y-2.5 text-[0.8125rem] sm:grid-cols-2">
            {details.map(([Icon, label, value]) => (
              <div key={label} className="flex items-center gap-2.5">
                <Icon className="text-ink-secondary size-4 shrink-0" aria-hidden />
                <dt className="text-ink-secondary">{label}</dt>
                <dd className="ml-auto text-right">{value}</dd>
              </div>
            ))}
          </dl>
        </div>
        <div className="grid gap-6 px-4 py-4 sm:px-5 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
          <div>
            <h3 className="mb-3 font-semibold">Evidence ({item.evidence.length})</h3>
            <ul className="space-y-2.5">
              {item.evidence.map(({ title, detail }) => (
                <li key={title} className="flex items-center gap-3">
                  <span className="bg-selected flex size-9 shrink-0 items-center justify-center rounded-lg">
                    <Flag className="text-link size-4" aria-hidden />
                  </span>
                  <span className="text-[0.8125rem]">
                    <span className="block font-medium">{title}</span>
                    <span className="text-ink-secondary">{detail}</span>
                  </span>
                </li>
              ))}
            </ul>
          </div>
          <div className="min-w-0">
            <h3 className="mb-3 font-semibold">Feature attribution</h3>
            <AttributionChart contributions={item.contributions} unit="log-odds" />
          </div>
        </div>
        <div className="space-y-2.5 px-4 py-4 sm:px-5">
          <Disclosure icon={Workflow} title="Trace" note="Features, score and policy">
            <ol className="space-y-1.5">
              {item.trace.map(({ step, detail }) => (
                <li key={step}>
                  <span className="font-medium">{step}.</span> {detail}
                </li>
              ))}
            </ol>
          </Disclosure>
          <Disclosure icon={FileText} title="Audit history" note={`${item.history.length} events`}>
            <ol className="space-y-1.5">
              {item.history.map(({ at, actor, action }, index) => (
                <li key={index}>
                  <time dateTime={at} className="text-ink-secondary tabular-nums">
                    {formatInstant(at)}
                  </time>{" "}
                  <span className="font-medium">{actor}.</span> {action}
                </li>
              ))}
            </ol>
          </Disclosure>
        </div>
        <div className="px-4 py-4 sm:px-5">
          <ReviewDecision item={item} onDecide={onDecide} />
        </div>
      </Settle>
    </section>
  );
}
