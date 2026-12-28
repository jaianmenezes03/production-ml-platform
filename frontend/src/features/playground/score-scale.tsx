/** Where the score and the thresholds stand from 0 to 1. The same values are in text beside it. */
export function ScoreScale({
  score,
  thresholds,
}: {
  score: number;
  thresholds: (number | null)[];
}) {
  const at = (value: number) => ({ left: `${value * 100}%` });
  return (
    <div aria-hidden>
      <div className="bg-grid relative h-1.5 rounded-full">
        {thresholds.map(
          (threshold, index) =>
            threshold !== null && (
              <span
                key={index}
                className="bg-ink-secondary absolute -inset-y-1 w-px"
                style={at(threshold)}
              />
            ),
        )}
        <span
          className="border-panel bg-link absolute top-1/2 size-3.5 -translate-1/2 rounded-full border-2"
          style={at(score)}
        />
      </div>
      <div className="text-ink-secondary mt-2 flex justify-between font-mono text-xs">
        <span>0</span>
        <span>1</span>
      </div>
    </div>
  );
}
