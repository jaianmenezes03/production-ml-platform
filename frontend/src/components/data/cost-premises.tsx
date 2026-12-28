import type { CostPremises } from "@/evidence/schema";
import { formatNumber, formatShare } from "@/lib/format";
import { FieldList } from "./field-list";

export function CostPremisesList({ premises }: { premises: CostPremises }) {
  return (
    <FieldList
      fields={[
        {
          label: "Missed fraud loses",
          value: `${formatShare(premises.missed_fraud_loss_share)} of its amount`,
        },
        { label: "A review costs", value: formatNumber(premises.review_cost) },
        {
          label: "A review catches",
          value: `${formatShare(premises.review_catch_share)} of the frauds`,
        },
        {
          label: "Declining a good transaction costs",
          value: formatNumber(premises.declined_good_cost),
        },
      ]}
    />
  );
}
