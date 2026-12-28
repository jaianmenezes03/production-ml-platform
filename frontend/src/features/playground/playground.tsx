import { useEffect, useRef } from "react";
import { Panel } from "@/components/ui/panel";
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
    <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-2">
      <Panel title="Transaction" description="Made up. Never use the data of a real card.">
        <TransactionForm isPending={isPending} onSend={send} onCancel={cancel} last={exchange} />
      </Panel>
      <div ref={answer} className="scroll-mt-18 lg:sticky lg:top-18">
        <Panel title="Answer" description="As the service gave it. The page calculates nothing.">
          <AnswerPanel exchange={exchange} isPending={isPending} />
        </Panel>
      </div>
    </div>
  );
}
