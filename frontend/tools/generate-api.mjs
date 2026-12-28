// Writes src/api/generated from the contract that the service commits. With --check it only compares.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import openapiTS, { astToString } from "openapi-typescript";
import { format, resolveConfig } from "prettier";

const PREDICTION = "/v1/predictions";
const source = new URL("../../src/fraud_platform/serving/openapi.json", import.meta.url);
const folder = new URL("../src/api/generated/", import.meta.url);

/**
 * @typedef {{
 *   paths: Record<string, { post: { requestBody: { content: Record<string, { schema: unknown }> } } }>,
 *   components: { schemas: Record<string, unknown> },
 * }} Contract
 */
const text = readFileSync(source, "utf8");

/**
 * The schemas alone, to check at runtime what the types only promise. The format of a string is
 * left out, because `date-time` asks for a time zone and the times of the dataset have none.
 *
 * @param {string} name
 * @param {unknown} value
 */
const plain = (name, value) => {
  if (name === "$ref") return String(value).replace("#/components/schemas/", "#/$defs/");
  return name === "format" && typeof value === "string" ? undefined : value;
};
const contract = /** @type {unknown} */ (JSON.parse(text, plain));
const { paths, components } = /** @type {Contract} */ (contract);
const request = paths[PREDICTION]?.post.requestBody.content["application/json"]?.schema;
if (request === undefined) throw new Error(`The contract has no body for ${PREDICTION}`);

const types = astToString(await openapiTS(text));
const files = {
  // The same types, in the form that the lint of the console asks for.
  "schema.ts": types.replace(/\{\s*\[\w+: string\]: (\w+);\s*\}/g, "Record<string, $1>"),
  "contract.json": JSON.stringify({ request, definitions: components.schemas }),
};

for (const [name, content] of Object.entries(files)) {
  const file = new URL(name, folder);
  const options = await resolveConfig(fileURLToPath(file));
  const expected = await format(content, { ...options, filepath: name });
  if (!process.argv.includes("--check")) {
    mkdirSync(folder, { recursive: true });
    writeFileSync(file, expected);
    continue;
  }
  let current = "";
  try {
    // Git can change the ends of the lines on Windows.
    current = readFileSync(file, "utf8").replaceAll("\r\n", "\n");
  } catch {
    // A missing file is also different.
  }
  const same = current === expected;
  console.log(`${same ? "pass" : "FAIL"} src/api/generated/${name} follows the contract`);
  if (!same) process.exitCode = 1;
}
