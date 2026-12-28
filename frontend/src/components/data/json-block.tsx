import { ChevronDown } from "lucide-react";

const PART = /("(?:\\.|[^"\\])*")(\s*:)?|[^"]+/g;

/** Names and texts in two colors. The text itself never changes. */
function Line({ text }: { text: string }) {
  return [...text.matchAll(PART)].map(([part, quoted, colon], index) =>
    quoted === undefined ? (
      part
    ) : (
      <span key={index}>
        <span className={colon === undefined ? "text-rose" : "text-link"}>{quoted}</span>
        {colon}
      </span>
    ),
  );
}

const formatBytes = (text: string) => `${new TextEncoder().encode(text).length} B`;

/** The text that was sent or received. The keyboard can reach it, because it can scroll. */
export function JsonBlock({
  label,
  value,
  open,
  onToggle,
}: {
  label: string;
  value: unknown;
  open: boolean;
  onToggle: (open: boolean) => void;
}) {
  const lines = JSON.stringify(value, null, 2).split("\n");
  return (
    <details
      className="group border-grid overflow-hidden rounded-lg border"
      open={open}
      onToggle={(event) => {
        onToggle(event.currentTarget.open);
      }}
    >
      <summary className="bg-subtle flex min-h-10 cursor-pointer list-none items-center gap-3 px-3 text-[0.8125rem] font-medium">
        <ChevronDown className="size-4 -rotate-90 group-open:rotate-0" aria-hidden />
        <span className="flex-1">{label}</span>
        <span className="text-ink-secondary text-xs font-normal tabular-nums">
          {formatBytes(JSON.stringify(value))}
        </span>
      </summary>
      <pre
        role="region"
        aria-label={label}
        tabIndex={0}
        className="border-grid max-h-96 overflow-auto border-t py-2.5 pr-3 font-mono text-xs/5 -outline-offset-2"
      >
        {lines.map((line, index) => (
          <div key={index} className="flex">
            <span
              aria-hidden
              data-line={index + 1}
              className="text-ink-secondary w-10 shrink-0 pr-3 text-right select-none before:content-[attr(data-line)]"
            />
            <code>
              <Line text={line} />
            </code>
          </div>
        ))}
      </pre>
    </details>
  );
}
