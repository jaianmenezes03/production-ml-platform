import { z } from "zod";
import "@/lib/checks";
import generated from "./generated/contract.json";
import type { components, paths } from "./generated/schema";

/** The types and the checks come from the same contract, so a guard below never says more than it. */
type Schemas = components["schemas"];
export type PredictionRequest =
  paths["/v1/predictions"]["post"]["requestBody"]["content"]["application/json"];
export type PredictionAnswer = Schemas["PredictionAnswer"];
export type ErrorAnswer = Schemas["ErrorAnswer"];
export type ErrorCode = Schemas["ErrorCode"];
export type Decision = Schemas["Decision"];
export type RequestField = keyof PredictionRequest;

type JsonSchema = Extract<Parameters<typeof z.fromJSONSchema>[0], object>;

const { request, definitions } = generated;
const read = (schema: JsonSchema) =>
  z.fromJSONSchema({ ...schema, $defs: definitions } as JsonSchema);

const requestSchema = read(request as JsonSchema);
const answerSchema = read({ $ref: "#/$defs/PredictionAnswer" });
const errorSchema = read({ $ref: "#/$defs/ErrorAnswer" });

export const isRequest = (value: unknown): value is PredictionRequest =>
  requestSchema.safeParse(value).success;
export const isAnswer = (value: unknown): value is PredictionAnswer =>
  answerSchema.safeParse(value).success;
export const isErrorAnswer = (value: unknown): value is ErrorAnswer =>
  errorSchema.safeParse(value).success;

/** The fields that the contract refuses, each one once. */
export function refusedFields(value: unknown): RequestField[] {
  const { error } = requestSchema.safeParse(value);
  const names = new Set(error?.issues.map(({ path }) => path[0]));
  return REQUEST_FIELDS.filter((field) => names.has(field));
}

export const REQUEST_FIELDS = Object.keys(request.properties) as RequestField[];
export const CATEGORIES = request.properties.category.enum;
export const LIMITS = request.properties;
