import type { ReviewCase } from "@/features/reviews/cases";

/** Made up for the design. The clock never moves, so the same filters always find the same cases. */
export const REVIEW_CLOCK = "2026-01-14T11:00:00Z";

const CATEGORIES = ["shopping_net", "misc_net", "grocery_pos", "travel", "gas_transport"];
const AMOUNTS = [849, 1249.5, 399, 129, 749, 59, 199, 1099, 89, 499];

const at = (minutesBefore: number) =>
  `${new Date(Date.parse(REVIEW_CLOCK) - minutesBefore * 60_000).toISOString().slice(0, 19)}Z`;

export const REVIEW_CASES: ReviewCase[] = Array.from({ length: 58 }, (_, index): ReviewCase => {
  const score = Number((0.142 - index * 0.0022).toFixed(4));
  const amount = (AMOUNTS[index % AMOUNTS.length] ?? 50) + Math.floor(index / 10) * 7;
  const received = 22 + index * 23;
  // Two were already reviewed, so that every state of a case can be seen.
  const status = index === 11 ? "approved" : index === 17 ? "declined" : "waiting";
  const history = [
    { at: at(received), actor: "Prediction API", action: "Scored, and decided Review" },
    { at: at(received - 1), actor: "Review service", action: "Case opened" },
  ];
  return {
    id: `tx_${((index * 7919 + 36641) % 65536).toString(16).padStart(4, "0")}`,
    at: at(received),
    amount,
    category: CATEGORIES[index % CATEGORIES.length] ?? "misc_net",
    card: `card •••• ${String(4827 + index * 13).slice(-4)}`,
    distance: `${12 + ((index * 17) % 90)} km`,
    score,
    modelDecision: "Review",
    modelVersion: "Fixture model v1",
    status,
    evidence: [
      {
        title: "Unusual amount",
        detail: `${(1.4 + (index % 5) * 0.4).toFixed(1)} times the usual one`,
      },
      { title: "Late hour", detail: "Few purchases of this card at this time" },
      { title: "Distance", detail: "Farther than its last 30 days" },
    ],
    contributions: [
      { feature: "Amount", value: Number((0.36 - (index % 7) * 0.02).toFixed(2)) },
      { feature: "Hour of the day", value: 0.27 },
      { feature: "Distance", value: 0.14 },
      { feature: "Category", value: -0.1 },
      { feature: "History of the card", value: -0.15 },
    ],
    trace: [
      { step: "Features", detail: "17 features, history of the card found" },
      { step: "Score", detail: String(score) },
      { step: "Policy", detail: "Review from 0.01, decline from 0.15" },
    ],
    history:
      status === "waiting"
        ? history
        : [
            ...history,
            {
              at: at(received - 9),
              actor: "Reviewer 2",
              action:
                status === "approved"
                  ? "Approved in review. The cardholder confirmed the purchase"
                  : "Declined in review. The pattern matches a known fraud",
            },
          ],
  };
});
