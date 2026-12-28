import {
  CircleAlert,
  CircleCheck,
  CircleSlash,
  CircleX,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";
import type { ReactNode } from "react";
import type { Outcome } from "@/api/client";
import type { Decision, PredictionAnswer } from "@/api/contract";
import { FieldList, type Field } from "@/components/data/field-list";
import { Code } from "@/components/data/identifiers";
import { CopyButton } from "@/components/data/copy-button";
import { Figure } from "@/components/data/metric-value";
import { EmptyState, LoadingState, Message } from "@/components/feedback/states";
import { Settle } from "@/components/motion";
import { Badge } from "@/components/ui/badge";
import { TextLink } from "@/components/ui/text-link";
import { cn } from "@/lib/cn";
import { formatDatasetTime, formatInstant, formatNumber, formatWait } from "@/lib/format";
import { NEXT_STEPS, SILENCES } from "./problems";
import { ScoreScale } from "./score-scale";
import { ServedVersion } from "./served-version";
import type { Exchange } from "./use-prediction";

const DECISIONS: Record<Decision, { label: string; icon: LucideIcon; className: string }> = {
  approve: { label: "Approve", icon: CircleCheck, className: "bg-passed-soft text-passed" },
  review: { label: "Review", icon: TriangleAlert, className: "bg-rose-soft text-rose" },
  decline: { label: "Decline", icon: CircleX, className: "bg-blocked-soft text-blocked" },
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
  const { label, icon: Icon, className } = DECISIONS[answer.decision];
  return (
    <Settle className="space-y-4">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-4">
        <dl className="flex flex-wrap items-center gap-x-6 gap-y-3">
          <div>
            <dt className="sr-only">Decision</dt>
            <dd
              className={cn(
                "flex min-h-13 items-center gap-2.5 rounded-lg px-4 text-lg font-semibold",
                className,
              )}
            >
              <Icon className="size-6 shrink-0" aria-hidden />
              {label}
            </dd>
          </div>
          <div className="border-grid border-l pl-6">
            <dt className="text-ink-secondary text-xs">Score, on simulated data</dt>
            <dd className="mt-0.5 text-2xl font-semibold tracking-tight break-all tabular-nums">
              {formatNumber(score)}
            </dd>
          </div>
        </dl>
        <ScoreScale score={score} thresholds={thresholds} />
      </div>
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
          {
            label: "Request id",
            value: (
              <span className="flex items-center gap-1">
                <Code>{answer.request_id}</Code>
                <CopyButton label="Copy the request id" value={answer.request_id} />
              </span>
            ),
          },
          { label: "Digest of the files", value: <Code>{model.digest}</Code> },
        ]}
      />
      {answer.decision === "review" && (
        <p className="bg-rose-soft text-rose rounded-lg px-3 py-2.5 text-[0.8125rem]">
          The service asks for a human review. Sending from here does not create a case in the{" "}
          <TextLink to="/reviews" className="text-rose">
            review queue
          </TextLink>
          .
        </p>
      )}
    </Settle>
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
