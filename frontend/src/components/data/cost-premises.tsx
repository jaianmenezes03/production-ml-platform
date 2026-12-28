import type { CostPremises } from "@/evidence/schema";
import { formatNumber, formatShare } from "@/lib/format";
import { FieldList } from "./field-list";
import { Figure } from "./metric-value";

export function CostPremisesList({ premises }: { premises: CostPremises }) {
  return (
    <FieldList
      fields={[
        {
          label: "Missed fraud loses",
          value: (
            <>
              <Figure>{formatShare(premises.missed_fraud_loss_share)}</Figure> of its amount
            </>
          ),
        },
        { label: "A review costs", value: <Figure>{formatNumber(premises.review_cost)}</Figure> },
        {
          label: "A review catches",
          value: (
            <>
              <Figure>{formatShare(premises.review_catch_share)}</Figure> of the frauds
            </>
          ),
        },
        {
          label: "Declining a good transaction costs",
          value: <Figure>{formatNumber(premises.declined_good_cost)}</Figure>,
        },
      ]}
    />
  );
}
