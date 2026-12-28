import { useEffect, useRef } from "react";
import { UnavailableState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";
import { AnswerPanel } from "./answer-panel";
import { TransactionForm } from "./transaction-form";
import { usePrediction } from "./use-prediction";

export function Playground() {
  const { exchange, isPending, send, cancel } = usePrediction();
  const answer = useRef<HTMLDivElement>(null);

  // On a phone the answer is below the form. A refused field gets the focus instead.
  useEffect(() => {
    if (exchange === undefined) return;
    const { outcome } = exchange;
    const inTheForm = outcome.kind === "refused" && outcome.error.fields.length > 0;
    if (!inTheForm) answer.current?.scrollIntoView({ block: "nearest" });
  }, [exchange]);

  return (
    <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-2">
      <Panel
        title="Transaction input"
        description="Made up. Never use the data of a real card. Fields follow the serving schema."
      >
        <TransactionForm isPending={isPending} onSend={send} onCancel={cancel} last={exchange} />
      </Panel>
      <div className="space-y-4">
        <div ref={answer} className="scroll-mt-18 xl:sticky xl:top-18">
          <Panel title="Answer" description="As the service gave it. The page calculates nothing.">
            <AnswerPanel exchange={exchange} isPending={isPending} />
          </Panel>
        </div>
        <Panel title="Feature attribution">
          <UnavailableState title="No explanation contract" phase="a later decision">
            <p>
              SHAP is not part of the prediction API. A score is not an attribution, and this page
              does not invent one.
            </p>
          </UnavailableState>
        </Panel>
        <Panel title="Human review">
          <p className="text-ink-secondary">
            The playground does not approve or decline a case. When a review service exists, that
            work belongs in the <TextLink to="/reviews">Review Queue</TextLink>.
          </p>
        </Panel>
      </div>
    </div>
  );
}
