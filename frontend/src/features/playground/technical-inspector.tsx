import { useState } from "react";
import { JsonBlock } from "@/components/data/json-block";
import { EmptyState } from "@/components/feedback/states";
import { Button } from "@/components/ui/button";
import { Panel } from "@/components/ui/panel";
import type { Exchange } from "./use-prediction";

function responseOf(exchange: Exchange | undefined): unknown {
  const outcome = exchange?.outcome;
  if (outcome?.kind === "answer") return outcome.answer;
  return outcome?.kind === "refused" ? outcome.error : undefined;
}

/** The bodies as they travelled. The key of the service is not here, because the page never has it. */
export function TechnicalInspector({ exchange }: { exchange: Exchange | undefined }) {
  const [open, setOpen] = useState({ request: false, response: false });
  const response = responseOf(exchange);
  return (
    <Panel
      title="Request and response"
      description="The bodies as they were sent and received."
      action={
        exchange && (
          <div className="flex gap-1">
            <Button
              variant="ghost"
              onClick={() => {
                setOpen({ request: true, response: true });
              }}
            >
              Expand all
            </Button>
            <Button
              variant="ghost"
              onClick={() => {
                setOpen({ request: false, response: false });
              }}
            >
              Collapse all
            </Button>
          </div>
        )
      }
    >
      {exchange ? (
        <div className="space-y-2.5">
          <JsonBlock
            label="Request body"
            value={exchange.request}
            open={open.request}
            onToggle={(request) => {
              setOpen((current) => ({ ...current, request }));
            }}
          />
          {response === undefined ? (
            <p className="text-ink-secondary text-[0.8125rem]">There is no response body.</p>
          ) : (
            <JsonBlock
              label="Response body"
              value={response}
              open={open.response}
              onToggle={(next) => {
                setOpen((current) => ({ ...current, response: next }));
              }}
            />
          )}
        </div>
      ) : (
        <EmptyState title="There is nothing to inspect">
          <p>Both bodies appear here after a prediction.</p>
        </EmptyState>
      )}
    </Panel>
  );
}
