import {
  ArrowDown,
  ArrowRight,
  Database,
  Layers,
  Settings,
  ShieldCheck,
  SquareCheckBig,
  type LucideIcon,
} from "lucide-react";
import { Fragment, useState } from "react";
import { FieldList, type Field } from "@/components/data/field-list";
import { Checksums, Code, CommitLink } from "@/components/data/identifiers";
import { Figure, NotMeasured } from "@/components/data/metric-value";
import { Settle } from "@/components/motion";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";
import { modelLabel } from "@/evidence/labels";
import type { Attempt, History } from "@/evidence/schema";
import { cn } from "@/lib/cn";
import { formatCount, formatDay, formatInstant, formatThreshold, shortId } from "@/lib/format";
import type { Side } from "./comparison";
import { AttemptBadge, finishedReport } from "./result-badge";

interface Step {
  name: string;
  icon: LucideIcon;
  summary: [string, string];
  fields: Field[];
  blocked?: boolean;
}

/** Each step only has what the records say, from the data to the decision of the promotion. */
function stepsOf(history: History, { version, run }: Side, attempt: Attempt | undefined): Step[] {
  const { validation } = run.evaluations;
  const result = attempt && finishedReport(attempt)?.result;
  return [
    {
      name: "Dataset",
      icon: Database,
      summary: ["Sparkov, simulated", `${Object.keys(run.data_checksums).length} files`],
      fields: [{ label: "Checksums", value: <Checksums checksums={run.data_checksums} /> }],
    },
    {
      name: "Training run",
      icon: Settings,
      summary: [shortId(run.run_id), modelLabel(run.model)],
      fields: [
        { label: "Run in MLflow", value: <Code>{run.run_id}</Code> },
        { label: "Commit", value: <CommitLink commit={run.git_commit} /> },
        { label: "Started", value: <Figure>{formatInstant(run.started_at)}</Figure> },
        { label: "Features", value: <Figure>{formatCount(run.features.length)}</Figure> },
        { label: "Seed", value: <Code>{String(run.seed)}</Code> },
      ],
    },
    {
      name: "Validation",
      icon: SquareCheckBig,
      summary: [
        `${formatCount(validation.rows)} rows`,
        `from ${formatDay(validation.split_period.first_timestamp)}`,
      ],
      fields: [
        {
          label: "Period",
          value: (
            <Figure>
              {formatDay(validation.split_period.first_timestamp)} to{" "}
              {formatDay(validation.split_period.last_timestamp)}
            </Figure>
          ),
        },
        { label: "Transactions", value: <Figure>{formatCount(validation.rows)}</Figure> },
        { label: "Frauds", value: <Figure>{formatCount(validation.frauds)}</Figure> },
      ],
    },
    {
      name: "Registry",
      icon: Layers,
      summary: [history.model_name, `version ${version.version}`],
      fields: [
        {
          label: "Version",
          value: (
            <TextLink to={`/models/versions/${version.version}`}>
              Origin of version {version.version}
            </TextLink>
          ),
        },
        { label: "Registered", value: <Figure>{formatInstant(version.created_at)}</Figure> },
        { label: "Digest of the files", value: <Code>{version.digest}</Code> },
        {
          label: "Review and decline from",
          value: (
            <Figure>
              {formatThreshold(version.review_threshold)} and{" "}
              {formatThreshold(version.decline_threshold)}
            </Figure>
          ),
        },
      ],
    },
    {
      name: "Promotion",
      icon: ShieldCheck,
      blocked: result === "blocked",
      summary: [
        attempt ? `attempt ${shortId(attempt.attempt_id)}` : "never tried",
        result ?? "no result",
      ],
      fields: attempt
        ? [
            { label: "Result", value: <AttemptBadge attempt={attempt} /> },
            {
              label: "Attempt",
              value: (
                <TextLink to={`/models/attempts/${attempt.attempt_id}`}>
                  Gates of attempt {shortId(attempt.attempt_id)}
                </TextLink>
              ),
            },
            { label: "Commit that decided", value: <CommitLink commit={attempt.git_commit} /> },
          ]
        : [{ label: "Result", value: <NotMeasured>Never tried</NotMeasured> }],
    },
  ];
}

export function Lineage({
  history,
  side,
  attempt,
}: {
  history: History;
  side: Side;
  attempt: Attempt | undefined;
}) {
  const steps = stepsOf(history, side, attempt);
  // The decision is what a reader looks for first.
  const [selected, setSelected] = useState(steps.length - 1);
  const current = steps[selected];
  return (
    <Panel
      title="Model lineage"
      description={`From the data to the decision, for version ${side.version.version}. Choose a step to see its record.`}
      className="lg:col-span-8"
    >
      <ol className="flex flex-col items-stretch gap-2 md:flex-row md:items-center">
        {steps.map(({ name, icon: Icon, summary: [first, second], blocked }, index) => (
          <Fragment key={name}>
            {index > 0 && (
              <li aria-hidden className="text-ink-secondary flex shrink-0 justify-center">
                <ArrowDown className="size-4 md:hidden" />
                <ArrowRight className="hidden size-4 md:block" />
              </li>
            )}
            <li className="min-w-0 flex-1">
              <button
                type="button"
                aria-pressed={index === selected}
                className={cn(
                  "flex w-full cursor-pointer flex-col items-center gap-1 rounded-xl border px-2 py-3 text-center text-xs",
                  blocked ? "border-rose/30 bg-rose-soft" : "border-grid bg-subtle",
                  "hover:border-link aria-pressed:border-link aria-pressed:ring-link aria-pressed:ring-1",
                )}
                onClick={() => {
                  setSelected(index);
                }}
              >
                <Icon className={cn("size-5", blocked ? "text-rose" : "text-link")} aria-hidden />
                <span className="font-semibold">{name}</span>
                <span className="text-ink-secondary w-full truncate">{first}</span>
                <span
                  className={cn("w-full truncate", blocked ? "text-rose" : "text-ink-secondary")}
                >
                  {second}
                </span>
              </button>
            </li>
          </Fragment>
        ))}
      </ol>
      {current && (
        <div aria-live="polite" className="border-grid mt-4 border-t pt-4">
          <Settle key={current.name}>
            <h3 className="mb-3 font-medium">{current.name}</h3>
            <FieldList fields={current.fields} />
          </Settle>
        </div>
      )}
    </Panel>
  );
}
