export function Brand() {
  return (
    <span className="inline-flex items-center gap-2">
      <svg viewBox="0 0 32 32" className="size-7 shrink-0" aria-hidden>
        <path d="M13 5h15l-3 6H11z" className="fill-series-other" />
        <path d="M10 13h13l-3 6h-8z" className="fill-series" />
        <path d="M9 5h4L7 27H3z" className="fill-link" />
      </svg>
      <span className="text-xl font-semibold tracking-tight">
        fraudops<span className="text-rose">.</span>
      </span>
    </span>
  );
}
