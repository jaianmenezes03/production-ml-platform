import { Check, X } from "lucide-react";
import { AlertDialog } from "radix-ui";
import { useState } from "react";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { Button } from "@/components/ui/button";
import { SelectField } from "@/components/ui/field";
import { isWaiting, REASONS, type ReviewCase, type ReviewStatus } from "./cases";

type Verdict = Exclude<ReviewStatus, "waiting">;

const VERBS: Record<Verdict, { verb: string; icon: typeof Check; look: string }> = {
  approved: { verb: "Approve", icon: Check, look: "border-series/40 bg-selected text-link" },
  declined: { verb: "Decline", icon: X, look: "border-rose/30 bg-rose-soft text-rose" },
};

/** Needs a reason and a confirmation. It changes only this tab, and it says so where it is pressed. */
export function ReviewDecision({
  item,
  onDecide,
}: {
  item: ReviewCase;
  onDecide: (status: Verdict, reason: string) => void;
}) {
  const [reason, setReason] = useState("");
  const [missing, setMissing] = useState(false);
  const [asked, setAsked] = useState<Verdict>();
  if (!isWaiting(item)) {
    return (
      <p role="status" className="text-ink-secondary">
        This case was reviewed, so it cannot be decided again. The fraud label is a separate record,
        and it is not confirmed.
      </p>
    );
  }
  return (
    <div>
      <div className="flex flex-wrap items-start gap-3">
        <SelectField
          label="Reason of the decision"
          hint="Required. It goes to the history of the case."
          error={missing ? "Choose a reason first" : undefined}
          className="min-w-56 flex-1"
          value={reason}
          onChange={(event) => {
            setReason(event.target.value);
            setMissing(false);
          }}
        >
          <option value="">Select a reason</option>
          {REASONS.map((text) => (
            <option key={text}>{text}</option>
          ))}
        </SelectField>
        <div className="flex gap-3 sm:pt-6">
          {(["approved", "declined"] as const).map((verdict) => {
            const { verb, icon: Icon, look } = VERBS[verdict];
            return (
              <Button
                key={verdict}
                className={look}
                onClick={() => {
                  if (reason === "") setMissing(true);
                  else setAsked(verdict);
                }}
              >
                <Icon className="size-4" aria-hidden />
                {verb}
              </Button>
            );
          })}
        </div>
      </div>
      <p className="text-ink-secondary mt-2 flex flex-wrap items-center gap-2 text-xs">
        <FixtureBadge>Only in this tab</FixtureBadge>
        No service receives it, and a review is not a confirmed fraud label.
      </p>
      <AlertDialog.Root
        open={asked !== undefined}
        onOpenChange={(open) => {
          if (!open) setAsked(undefined);
        }}
      >
        <AlertDialog.Portal>
          <AlertDialog.Overlay className="bg-ink/30 fixed inset-0 z-40" />
          <AlertDialog.Content className="border-grid bg-panel shadow-raised fixed top-1/2 left-1/2 z-50 w-[min(28rem,calc(100vw-2rem))] -translate-1/2 rounded-xl border p-5">
            <AlertDialog.Title className="text-base font-semibold">
              {asked && VERBS[asked].verb} {item.id}?
            </AlertDialog.Title>
            <AlertDialog.Description className="text-ink-secondary mt-2">
              {reason}. This is a design fixture, so the decision stays in this tab and goes away
              when it is reloaded.
            </AlertDialog.Description>
            <div className="mt-5 flex justify-end gap-3">
              <AlertDialog.Cancel asChild>
                <Button>Go back</Button>
              </AlertDialog.Cancel>
              <AlertDialog.Action asChild>
                <Button
                  variant="primary"
                  onClick={() => {
                    if (asked) onDecide(asked, reason);
                  }}
                >
                  Confirm in this tab
                </Button>
              </AlertDialog.Action>
            </div>
          </AlertDialog.Content>
        </AlertDialog.Portal>
      </AlertDialog.Root>
    </div>
  );
}
