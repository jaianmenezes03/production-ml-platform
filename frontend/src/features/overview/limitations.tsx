import { Panel } from "@/components/ui/panel";
import { ExternalLink } from "@/components/ui/text-link";
import { MODEL_CARD_URL } from "@/lib/links";

const LIMITATIONS = [
  [
    "Simulated data",
    "Fraud follows the rules of a generator, and not the behavior of real people.",
  ],
  [
    "Similar periods",
    "Test comes right after validation and from the same simulator, so a stable result does not show that the model resists new kinds of fraud.",
  ],
  [
    "Simple costs",
    "Reviewers never block a good customer, and have no delay or limit. That makes the cost look lower than it would be.",
  ],
  ["One premise at a time", "The scenarios do not show how two premises act together."],
  [
    "Test was used",
    "Any later choice based on these numbers needs new data to be measured fairly.",
  ],
] as const;

export function Limitations() {
  return (
    <Panel title="Limitations">
      <ul className="max-w-prose space-y-3">
        {LIMITATIONS.map(([title, text]) => (
          <li key={title}>
            <strong className="font-medium">{title}.</strong>{" "}
            <span className="text-ink-secondary">{text}</span>
          </li>
        ))}
      </ul>
      <p className="mt-4">
        <ExternalLink href={MODEL_CARD_URL}>Read the model card</ExternalLink>
      </p>
    </Panel>
  );
}
