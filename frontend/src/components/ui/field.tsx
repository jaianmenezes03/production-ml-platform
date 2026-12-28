import { ChevronDown } from "lucide-react";
import { useId, type ComponentProps } from "react";
import { cn } from "@/lib/cn";

const CONTROL =
  "border-control bg-panel shadow-card min-h-10 w-full rounded-lg border px-3 text-[0.8125rem] aria-invalid:border-blocked lg:min-h-9";

export function Select({ className, children, ...props }: ComponentProps<"select">) {
  return (
    <span className="relative block">
      <select
        className={cn(
          CONTROL,
          "hover:bg-subtle cursor-pointer appearance-none truncate pr-8",
          className,
        )}
        {...props}
      >
        {children}
      </select>
      <ChevronDown
        className="text-ink-secondary pointer-events-none absolute inset-y-0 right-2.5 my-auto size-4"
        aria-hidden
      />
    </span>
  );
}

interface FieldText {
  label: string;
  hint: string;
  error: string | undefined;
}

/** The ids that tie a control to its hint and its error, for a screen reader. */
function useField({ label, hint, error }: FieldText) {
  const id = useId();
  return {
    control: {
      id,
      "aria-describedby": error ? `${id}-hint ${id}-error` : `${id}-hint`,
      "aria-invalid": error !== undefined,
    },
    above: (
      <label htmlFor={id} className="mb-1 block text-[0.8125rem] font-medium">
        {label}
      </label>
    ),
    below: (
      <>
        <p id={`${id}-hint`} className="text-ink-secondary mt-1 text-xs">
          {hint}
        </p>
        {error && (
          <p id={`${id}-error`} className="text-blocked mt-1 text-xs font-medium">
            {error}
          </p>
        )}
      </>
    ),
  };
}

export function TextField({
  label,
  hint,
  error,
  className,
  ...props
}: FieldText & ComponentProps<"input">) {
  const { control, above, below } = useField({ label, hint, error });
  return (
    <div className={cn("min-w-0", className)}>
      {above}
      <input
        type="text"
        autoComplete="off"
        spellCheck={false}
        className={cn(CONTROL, "font-mono tabular-nums")}
        {...props}
        {...control}
      />
      {below}
    </div>
  );
}

export function SelectField({
  label,
  hint,
  error,
  className,
  ...props
}: FieldText & ComponentProps<"select">) {
  const { control, above, below } = useField({ label, hint, error });
  return (
    <div className={cn("min-w-0", className)}>
      {above}
      <Select {...props} {...control} />
      {below}
    </div>
  );
}
