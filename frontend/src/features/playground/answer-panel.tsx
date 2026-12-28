import { CircleAlert, CircleSlash } from "lucide-react";
import type { ComponentProps, ReactNode } from "react";
import type { Outcome } from "@/api/client";
import type { Decision, PredictionAnswer } from "@/api/contract";
import { FieldList, type Field } from "@/components/data/field-list";
import { Code } from "@/components/data/identifiers";
import { JsonBlock } from "@/components/data/json-block";
import { Figure } from "@/components/data/metric-value";
import { EmptyState, LoadingState, Message } from "@/components/feedback/states";
import { Badge } from "@/components/ui/badge";
import { formatDatasetTime, formatInstant, formatNumber, formatWait } from "@/lib/format";
import { NEXT_STEPS, SILENCES } from "./problems";
import { ScoreScale } from "./score-scale";
import { ServedVersion } from "./served-version";
import type { Exchange } from "./use-prediction";

const DECISIONS: Record<Decision, { label: string; tone: ComponentProps<typeof Badge>["tone"] }> = {
  approve: { label: "Approve", tone: "passed" },
  review: { label: "Review", tone: "attention" },
  decline: { label: "Decline", tone: "blocked" },
};

/** Not rounded, or a score close to it would seem to have the wrong decision. */
const thresholdOf = (value: number | null) => (value === null ? "Off" : formatNumber(value));

const waitOf = ({ milliseconds, receivedAt }: { milliseconds: number; receivedAt: string }) => [
  { label: "Waited in this browser", value: <Figure>{formatWait(milliseconds)}</Figure> },
  { label: "Received", value: <Figure>{formatInstant(receivedAt)}</Figure> },
];

function Details({ fields }: { fields: Field[] }) {
  return (
    <div className="border-grid border-t pt-4 [&>dl]:xl:grid-cols-2">
      <FieldList fields={fields} />
    </div>
  );
}

function Prediction({
  answer,
  ...received
}: {
  answer: PredictionAnswer;
  milliseconds: number;
  receivedAt: string;
}) {
  const { score, thresholds, model } = answer;
  const { label, tone } = DECISIONS[answer.decision];
  return (
    <div className="space-y-4">
      <dl className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <dt className="text-ink-secondary text-xs">Score, on simulated data</dt>
          <dd className="mt-1 font-mono text-xl font-semibold tracking-tight break-all tabular-nums sm:text-3xl">
            {formatNumber(score)}
          </dd>
        </div>
        <div>
          <dt className="text-ink-secondary text-xs">Decision</dt>
          <dd className="mt-1">
            <Badge tone={tone} dot className="px-3 py-1 text-sm">
              {label}
            </Badge>
          </dd>
        </div>
      </dl>
      <ScoreScale score={score} thresholds={[thresholds.review, thresholds.decline]} />
      <Details
        fields={[
          {
            label: "Review from a score of",
            value: <Figure>{thresholdOf(thresholds.review)}</Figure>,
          },
          {
            label: "Decline from a score of",
            value: <Figure>{thresholdOf(thresholds.decline)}</Figure>,
          },
          { label: "Version that answered", value: <ServedVersion model={model} /> },
          {
            label: "History of the card",
            value: answer.card_known ? "Known" : "None, scored as a new card",
          },
          {
            label: "Latest known transaction",
            value:
              answer.latest_known_transaction === null ? (
                "None"
              ) : (
                <Figure>{formatDatasetTime(answer.latest_known_transaction)}</Figure>
              ),
          },
          ...waitOf(received),
          { label: "Request id", value: <Code>{answer.request_id}</Code> },
          { label: "Digest of the files", value: <Code>{model.digest}</Code> },
        ]}
      />
      <JsonBlock label="Response body" value={answer} />
    </div>
  );
}

function Refusal({
  status,
  error,
  retryAfter,
  ...received
}: Omit<Extract<Outcome, { kind: "refused" }>, "kind">) {
  return (
    <div className="space-y-4">
      <Message
        icon={<CircleAlert aria-hidden />}
        tone="blocked"
        title={
          <span className="flex flex-wrap items-center gap-2">
            {error.message}
            <Badge tone="blocked">
              {status} {error.code}
            </Badge>
          </span>
        }
      >
        <p>{NEXT_STEPS[error.code]}</p>
        {retryAfter !== null && <p>The service asks to wait {retryAfter} s.</p>}
        {error.fields.length > 0 && (
          <ul className="list-disc space-y-1 pl-4">
            {error.fields.map(({ field, problem }, index) => (
              <li key={index}>
                <Code>{field ?? "request"}</Code>, <Code>{problem}</Code>
              </li>
            ))}
          </ul>
        )}
      </Message>
      <Details
        fields={[
          { label: "Request id", value: <Code>{error.request_id}</Code> },
          ...waitOf(received),
        ]}
      />
      <JsonBlock label="Response body" value={error} />
    </div>
  );
}

function contentOf(outcome: Outcome): ReactNode {
  if (outcome.kind === "answer") return <Prediction {...outcome} />;
  if (outcome.kind === "refused") return <Refusal {...outcome} />;
  const { title, message } = SILENCES[outcome.kind];
  const cancelled = outcome.kind === "cancelled";
  return (
    <Message
      icon={cancelled ? <CircleSlash aria-hidden /> : <CircleAlert aria-hidden />}
      tone={cancelled ? "neutral" : "blocked"}
      title={title}
    >
      <p>{message}</p>
      {outcome.kind === "unreadable" && <p>Its status was {outcome.status}.</p>}
    </Message>
  );
}

/**
 * A screen reader hears each new answer, because the focus stays in the form. The live region is
 * always there, since one that arrives with its text is often not read.
 */
export function AnswerPanel({
  exchange,
  isPending,
}: {
  exchange: Exchange | undefined;
  isPending: boolean;
}) {
  return (
    <div aria-live="polite" aria-busy={isPending}>
      {isPending && <LoadingState label="Waiting for the service" />}
      {!isPending && exchange && contentOf(exchange.outcome)}
      {!isPending && !exchange && (
        <EmptyState title="Nothing was sent yet">
          <p>Choose an example or fill in the form, and send it.</p>
        </EmptyState>
      )}
    </div>
  );
}
