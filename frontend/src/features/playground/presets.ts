import type { FormValues } from "./fields";

export interface Preset {
  name: string;
  description: string;
  values: Omit<FormValues, "transaction_id">;
}

/** Made-up transactions. None says which decision it gets, because only the service knows. */
export const PRESETS: [Preset, ...Preset[]] = [
  {
    name: "Groceries at noon",
    description: "A small purchase near home, with a card that the store does not know.",
    values: {
      card_id: "1000000",
      time: "2020-07-01T12:30:00",
      amount: "42.5",
      category: "grocery_pos",
      latitude: "40",
      longitude: "-75",
      merchant_latitude: "40.1",
      merchant_longitude: "-75.1",
    },
  },
  {
    name: "Online purchase at night",
    description: "A large amount at 23:15, with a card that the store does not know.",
    values: {
      card_id: "1000001",
      time: "2020-07-01T23:15:00",
      amount: "980",
      category: "shopping_net",
      latitude: "40",
      longitude: "-75",
      merchant_latitude: "40.8",
      merchant_longitude: "-74.2",
    },
  },
  {
    name: "Card with history",
    description: "Card 1 has a history if the training split was loaded in the store.",
    values: {
      card_id: "1",
      time: "2020-10-03T12:00:00",
      amount: "64.9",
      category: "gas_transport",
      latitude: "40",
      longitude: "-75",
      merchant_latitude: "40.3",
      merchant_longitude: "-75.4",
    },
  },
  {
    name: "Older than the history",
    description: "The same card in 2019. The service refuses it if it knows a later transaction.",
    values: {
      card_id: "1",
      time: "2019-01-01T12:00:00",
      amount: "64.9",
      category: "gas_transport",
      latitude: "40",
      longitude: "-75",
      merchant_latitude: "40.3",
      merchant_longitude: "-75.4",
    },
  },
];

/** The service refuses an id that it knows with other values. */
const newTransactionId = (): string => `playground-${crypto.randomUUID()}`;

export const valuesOf = (preset: Preset): FormValues => ({
  transaction_id: newTransactionId(),
  ...preset.values,
});
