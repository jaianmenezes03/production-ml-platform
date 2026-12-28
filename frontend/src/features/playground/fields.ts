import type { FieldErrors, Resolver } from "react-hook-form";
import {
  isRequest,
  LIMITS,
  refusedFields,
  REQUEST_FIELDS,
  type PredictionRequest,
  type RequestField,
} from "@/api/contract";
import { formatNumber } from "@/lib/format";

/** Everything is text while it is typed, so that "1." and "" are not turned into another number. */
export type FormValues = Record<RequestField, string>;

const between = (field: "latitude" | "longitude" | "merchant_latitude" | "merchant_longitude") =>
  `A number from ${LIMITS[field].minimum} to ${LIMITS[field].maximum}`;

export const FIELDS: Record<RequestField, { label: string; hint: string }> = {
  transaction_id: {
    label: "Transaction id",
    hint: "Up to 64 letters, digits or . _ : -",
  },
  card_id: {
    label: "Card id",
    // The service accepts larger ones, and a browser would round them to another card.
    hint: `A whole number from ${LIMITS.card_id.minimum} to ${formatNumber(Number.MAX_SAFE_INTEGER)}`,
  },
  time: { label: "Time", hint: "As 2020-07-01T12:30:00, without time zone" },
  amount: { label: "Amount", hint: `A number above ${LIMITS.amount.exclusiveMinimum}` },
  category: { label: "Category", hint: "The kind of merchant" },
  latitude: { label: "Cardholder latitude", hint: between("latitude") },
  longitude: { label: "Cardholder longitude", hint: between("longitude") },
  merchant_latitude: { label: "Merchant latitude", hint: between("merchant_latitude") },
  merchant_longitude: { label: "Merchant longitude", hint: between("merchant_longitude") },
};

const NUMBER = /^-?\d+(\.\d+)?$/;

function toJson(field: RequestField, text: string): string | number {
  const value = text.trim();
  // What is not a number stays as text, and the contract refuses it.
  return LIMITS[field].type !== "string" && NUMBER.test(value) ? Number(value) : value;
}

/** The body as it would be sent. It can still be one that the contract refuses. */
export const toBody = (values: FormValues): unknown =>
  Object.fromEntries(REQUEST_FIELDS.map((field) => [field, toJson(field, values[field])]));

/** Only for the reader, because the service checks everything again. */
export const resolver: Resolver<FormValues, unknown, PredictionRequest> = (values) => {
  const body = toBody(values);
  if (isRequest(body)) return { values: body, errors: {} };
  const errors: FieldErrors<FormValues> = {};
  for (const field of refusedFields(body)) {
    const empty = values[field].trim() === "";
    errors[field] = {
      type: "contract",
      message: empty ? "This field is required" : "This value is not accepted",
    };
  }
  return { values: {}, errors };
};
