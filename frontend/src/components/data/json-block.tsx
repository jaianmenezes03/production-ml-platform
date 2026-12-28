/** The text that was sent or received. The keyboard can reach it, because it can scroll. */
export function JsonBlock({ label, value }: { label: string; value: unknown }) {
  return (
    <details className="group">
      <summary className="text-link w-fit cursor-pointer text-[0.8125rem] font-medium">
        {label}
      </summary>
      <pre
        role="region"
        aria-label={label}
        tabIndex={0}
        className="border-grid bg-page mt-2 overflow-x-auto rounded-md border p-3 font-mono text-xs"
      >
        {JSON.stringify(value, null, 2)}
      </pre>
    </details>
  );
}
