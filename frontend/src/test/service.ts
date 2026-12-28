import type { ErrorAnswer, PredictionAnswer, PredictionRequest } from "@/api/contract";

/** Made-up messages of the contract. They never stand for a real prediction. */
export const REQUEST: PredictionRequest = {
  transaction_id: "test-1",
  card_id: 7,
  time: "2020-07-01T12:30:00",
  amount: 12.5,
  category: "travel",
  latitude: 40,
  longitude: -75,
  merchant_latitude: 40.5,
  merchant_longitude: -75.5,
};

export const ANSWER: PredictionAnswer = {
  request_id: "a".repeat(32),
  score: 0.0123456789,
  decision: "review",
  thresholds: { review: 0.01, decline: 0.2 },
  model: { name: "fraud-model", version: 7, digest: "b".repeat(64) },
  card_known: false,
  latest_known_transaction: null,
};

export const REFUSAL: ErrorAnswer = {
  code: "store_unavailable",
  message: "The history of the card could not be read",
  request_id: "c".repeat(32),
  fields: [],
};
