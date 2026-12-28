import { Send, X } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useForm, useWatch, type SubmitHandler } from "react-hook-form";
import type { Outcome } from "@/api/client";
import {
  CATEGORIES,
  isRequest,
  REQUEST_FIELDS,
  type PredictionRequest,
  type RequestField,
} from "@/api/contract";
import { JsonBlock } from "@/components/data/json-block";
import { Button } from "@/components/ui/button";
import { SelectField, TextField } from "@/components/ui/field";
import { cn } from "@/lib/cn";
import { FIELDS, resolver, toBody, type FormValues } from "./fields";
import { PRESETS, valuesOf, type Preset } from "./presets";
import type { Exchange } from "./use-prediction";

function Presets({ chosen, onChoose }: { chosen: Preset; onChoose: (preset: Preset) => void }) {
  return (
    <div>
      <div role="group" aria-label="Examples" className="flex flex-wrap gap-2">
        {PRESETS.map((preset) => (
          <Button
            key={preset.name}
            aria-pressed={preset === chosen}
            className={cn(
              "text-[0.8125rem]",
              preset === chosen && "border-link bg-accent-soft text-link hover:bg-accent-soft",
            )}
            onClick={() => {
              onChoose(preset);
            }}
          >
            {preset.name}
          </Button>
        ))}
      </div>
      <p className="text-ink-secondary mt-2 text-xs">{chosen.description}</p>
    </div>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="min-w-0">
      <legend className="mb-2 font-medium">{title}</legend>
      <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">{children}</div>
    </fieldset>
  );
}

/** The fields that the service refused, although the form accepted them. */
function refusedByService(
  outcome: Outcome | undefined,
): { field: RequestField; problem: string }[] {
  if (outcome?.kind !== "refused") return [];
  return outcome.error.fields.flatMap(({ field, problem }) => {
    const known = REQUEST_FIELDS.find((name) => name === field);
    return known ? [{ field: known, problem }] : [];
  });
}

export function TransactionForm({
  isPending,
  onSend,
  onCancel,
  last,
}: {
  isPending: boolean;
  onSend: (request: PredictionRequest) => Promise<Outcome | undefined>;
  onCancel: () => void;
  last: Exchange | undefined;
}) {
  const [preset, setPreset] = useState<Preset>(PRESETS[0]);
  const [initial] = useState(() => valuesOf(PRESETS[0]));
  const { register, handleSubmit, reset, setError, getValues, control, formState } = useForm<
    FormValues,
    unknown,
    PredictionRequest
  >({ defaultValues: initial, resolver, mode: "onTouched" });

  const written = toBody(useWatch({ control, compute: (values) => values }));
  const body = isRequest(written) ? written : undefined;
  const answered = last?.outcome.kind === "answer" || last?.outcome.kind === "refused";
  const changed = answered && JSON.stringify(last.request) !== JSON.stringify(written);

  // The button that cancels goes away with the focus.
  const submitButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (last?.outcome.kind === "cancelled") submitButton.current?.focus();
  }, [last]);

  const submit: SubmitHandler<PredictionRequest> = async (request) => {
    const problems = refusedByService(await onSend(request));
    // The form can change while the request runs, and the problems are not of the new values.
    if (JSON.stringify(toBody(getValues())) !== JSON.stringify(request)) return;
    problems.forEach(({ field, problem }, index) => {
      setError(
        field,
        { type: "service", message: `The service refused it, ${problem}` },
        { shouldFocus: index === 0 },
      );
    });
  };

  const field = (name: RequestField) => ({
    ...FIELDS[name],
    ...register(name),
    error: formState.errors[name]?.message,
  });

  return (
    <form noValidate onSubmit={(event) => void handleSubmit(submit)(event)} className="space-y-5">
      <Presets
        chosen={preset}
        onChoose={(next) => {
          setPreset(next);
          reset(valuesOf(next));
        }}
      />
      <Group title="Identification">
        <TextField {...field("transaction_id")} className="sm:col-span-2" />
        <TextField {...field("card_id")} inputMode="numeric" />
        <TextField {...field("time")} />
      </Group>
      <Group title="Purchase">
        <TextField {...field("amount")} inputMode="decimal" />
        <SelectField {...field("category")}>
          {CATEGORIES.map((category) => (
            <option key={category}>{category}</option>
          ))}
        </SelectField>
      </Group>
      <Group title="Places">
        <TextField {...field("latitude")} />
        <TextField {...field("longitude")} />
        <TextField {...field("merchant_latitude")} />
        <TextField {...field("merchant_longitude")} />
      </Group>
      {body && <JsonBlock label="Request body" value={body} />}
      <div className="border-grid flex flex-wrap items-center gap-3 border-t pt-4">
        <Button
          ref={submitButton}
          type="submit"
          disabled={isPending}
          className="border-link bg-link text-panel hover:bg-link/90"
        >
          <Send className="size-4" aria-hidden />
          {isPending ? "Waiting for the service" : "Send to the service"}
        </Button>
        {isPending && (
          <Button onClick={onCancel}>
            <X className="size-4" aria-hidden />
            Cancel
          </Button>
        )}
        <p className="text-ink-secondary text-xs">
          {changed
            ? "The form changed after the answer, which is for the values sent before."
            : "Sending does not add the transaction to the history of the card."}
        </p>
      </div>
    </form>
  );
}
