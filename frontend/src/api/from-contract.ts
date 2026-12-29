import * as z from "zod/mini";

type Keywords = Record<string, unknown>;
type Definitions = Record<string, object>;

const NOTES = ["title", "description", "examples"];
const REFERENCE = "#/$defs/";

/**
 * The checks of a schema of the contract. `z.fromJSONSchema` does the same for any schema, and brings
 * all of Zod to the page. This one knows only what the contract uses, and refuses the rest, so a new
 * keyword stops the tests instead of being ignored.
 */
export function fromContract(schema: object, definitions: Definitions): z.ZodMiniType {
  const left = new Map(
    Object.entries(schema as Keywords).filter(([name]) => !NOTES.includes(name)),
  );
  const take = (name: string): unknown => {
    const value = left.get(name);
    left.delete(name);
    return value;
  };
  const read = (inner: unknown) => fromContract(inner as object, definitions);

  const reference = take("$ref") as string | undefined;
  const options = take("anyOf") as object[] | undefined;
  const result =
    reference !== undefined
      ? read(definition(reference, definitions))
      : options !== undefined
        ? z.union(options.map(read))
        : ofType(take, read);
  if (left.size > 0) throw new Error(`The console cannot check ${[...left.keys()].join(", ")}`);
  return result;
}

function definition(reference: string, definitions: Definitions): object {
  const found = definitions[reference.replace(REFERENCE, "")];
  if (found === undefined) throw new Error(`The contract has no ${reference}`);
  return found;
}

function ofType(
  take: (name: string) => unknown,
  read: (schema: unknown) => z.ZodMiniType,
): z.ZodMiniType {
  const type = take("type");
  switch (type) {
    case "null":
      return z.null();
    case "boolean":
      return z.boolean();
    case "string": {
      const values = take("enum") as string[] | undefined;
      if (values !== undefined) return z.enum(values);
      const pattern = take("pattern") as string | undefined;
      return pattern === undefined ? z.string() : z.string().check(z.regex(new RegExp(pattern)));
    }
    case "integer":
    case "number": {
      const lowest = take("minimum") as number | undefined;
      const highest = take("maximum") as number | undefined;
      const above = take("exclusiveMinimum") as number | undefined;
      const limits = [
        ...(lowest === undefined ? [] : [z.minimum(lowest)]),
        ...(highest === undefined ? [] : [z.maximum(highest)]),
        ...(above === undefined ? [] : [z.gt(above)]),
      ];
      return (type === "integer" ? z.int() : z.number()).check(...limits);
    }
    case "array":
      return z.array(read(take("items")));
    case "object": {
      const required = (take("required") ?? []) as string[];
      const fields = Object.entries(take("properties") as Keywords).map(([name, field]) => {
        const check = read(field);
        return [name, required.includes(name) ? check : z.optional(check)] as const;
      });
      const shape = Object.fromEntries(fields);
      const others = take("additionalProperties");
      if (others !== undefined && others !== false) {
        throw new Error("The console cannot check additionalProperties");
      }
      return others === false ? z.strictObject(shape) : z.looseObject(shape);
    }
    default:
      throw new Error(`The console cannot check the type ${String(type)}`);
  }
}
