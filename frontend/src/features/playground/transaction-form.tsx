import { Play, X } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useForm, useWatch, type SubmitHandler } from "react-hook-form";
import type { Outcome } from "@/api/client";
import {
  CATEGORIES,
  REQUEST_FIELDS,
  type PredictionRequest,
  type RequestField,
} from "@/api/contract";
import { Button } from "@/components/ui/button";
import { SelectField, TextField } from "@/components/ui/field";
import { FIELDS, resolver, toBody, type FormValues } from "./fields";
import { PRESETS, valuesOf, type Preset } from "./presets";
import type { Exchange } from "./use-prediction";

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="min-w-0">
      <legend className="mb-2 text-[0.8125rem] font-semibold">{title}</legend>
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
    <form noValidate onSubmit={(event) => void handleSubmit(submit)(event)} className="space-y-4">
      <SelectField
        label="Scenario preset"
        hint={preset.description}
        error={undefined}
        value={preset.name}
        onChange={(event) => {
          const next = PRESETS.find(({ name }) => name === event.target.value) ?? PRESETS[0];
          setPreset(next);
          reset(valuesOf(next));
        }}
      >
        {PRESETS.map(({ name }) => (
          <option key={name}>{name}</option>
        ))}
      </SelectField>
      <TextField {...field("amount")} inputMode="decimal" />
      <SelectField {...field("category")}>
        {CATEGORIES.map((category) => (
          <option key={category}>{category}</option>
        ))}
      </SelectField>
      <TextField {...field("time")} />
      <TextField {...field("card_id")} inputMode="numeric" />
      <Group title="Places">
        <TextField {...field("latitude")} />
        <TextField {...field("longitude")} />
        <TextField {...field("merchant_latitude")} />
        <TextField {...field("merchant_longitude")} />
      </Group>
      <TextField {...field("transaction_id")} />
      <div className="border-grid flex flex-wrap items-center gap-3 border-t pt-4">
        <Button
          ref={submitButton}
          type="submit"
          disabled={isPending}
          variant="primary"
          className="flex-1"
        >
          <Play className="size-4" aria-hidden />
          {isPending ? "Waiting for the service" : "Run prediction"}
        </Button>
        {isPending && (
          <Button onClick={onCancel}>
            <X className="size-4" aria-hidden />
            Cancel
          </Button>
        )}
        <p className="text-ink-secondary w-full text-xs">
          {changed
            ? "The form changed after the answer, which is for the values sent before."
            : "Sending does not add the transaction to the history of the card."}
        </p>
      </div>
    </form>
  );
}
