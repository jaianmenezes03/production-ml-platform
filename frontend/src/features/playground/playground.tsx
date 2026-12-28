import { useEffect, useRef } from "react";
import { useDesignFixture } from "@/components/data/design-profile";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { Panel } from "@/components/ui/panel";
import { AnswerPanel } from "./answer-panel";
import { Explanation } from "./explanation";
import { TechnicalInspector } from "./technical-inspector";
import { TransactionForm } from "./transaction-form";
import { usePrediction } from "./use-prediction";

export function Playground() {
  const { exchange, isPending, send, cancel } = usePrediction();
  const fixture = useDesignFixture();
  const answer = useRef<HTMLDivElement>(null);

  // On a phone the answer is below the form. A refused field gets the focus instead.
  useEffect(() => {
    if (exchange === undefined) return;
    const { outcome } = exchange;
    const inTheForm = outcome.kind === "refused" && outcome.error.fields.length > 0;
    if (!inTheForm) answer.current?.scrollIntoView({ block: "nearest" });
  }, [exchange]);

  return (
    <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(20rem,26rem)_minmax(0,1fr)]">
      <Panel title="Transaction input" description="Made up. Never use the data of a real card.">
        <TransactionForm isPending={isPending} onSend={send} onCancel={cancel} last={exchange} />
      </Panel>
      <div className="min-w-0 space-y-4">
        <div ref={answer} className="scroll-mt-20">
          <Panel
            title="Prediction result"
            badge={fixture && <FixtureBadge>Illustrative answer</FixtureBadge>}
            description={
              fixture
                ? "The same made-up answer for every transaction. No model was asked."
                : "As the service gave it. The page calculates nothing."
            }
          >
            <AnswerPanel exchange={exchange} isPending={isPending} />
          </Panel>
        </div>
        <Explanation answered={exchange?.outcome.kind === "answer"} />
        <TechnicalInspector exchange={exchange} />
      </div>
    </div>
  );
}
