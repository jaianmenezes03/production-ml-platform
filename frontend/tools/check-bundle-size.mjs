// The limits come from the first build, with some room. Raising one is a gate change.
import { readdirSync, readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";

const LIMITS = {
  // Everything that the first page needs before it can show a number.
  "First page, JavaScript": 330_000,
  "All pages, JavaScript": 370_000,
  "Recorded results": 40_000,
};

const folder = new URL("../dist/assets/", import.meta.url);
const files = readdirSync(folder);

/** @param {(name: string) => boolean} wanted */
const size = (wanted) =>
  files
    .filter(wanted)
    .reduce((total, name) => total + gzipSync(readFileSync(new URL(name, folder))).length, 0);

/** The chunks that a file imports at once, and the ones that those import. */
const reach = (/** @type {string} */ name, seen = new Set()) => {
  if (seen.has(name)) return seen;
  seen.add(name);
  const code = readFileSync(new URL(name, folder), "utf8");
  for (const [, next] of code.matchAll(/(?:from|import)\s*"\.\/([^"]+\.js)"/g))
    reach(String(next), seen);
  return seen;
};

const find = (/** @type {string} */ start) => {
  const name = files.find((file) => file.startsWith(start) && file.endsWith(".js"));
  if (name === undefined) throw new Error(`The build has no ${start} chunk`);
  return name;
};

const first = reach(find("overview-"), reach(find("index-")));
const measured = {
  "First page, JavaScript": size((name) => first.has(name)),
  "All pages, JavaScript": size((name) => name.endsWith(".js")),
  "Recorded results": size((name) => name.startsWith("history-") && name.endsWith(".json")),
};

for (const [name, limit] of Object.entries(LIMITS)) {
  const bytes = measured[/** @type {keyof typeof measured} */ (name)];
  // Nothing at all means that the build changed and the check no longer sees it.
  const passed = bytes > 0 && bytes <= limit;
  console.log(`${passed ? "pass" : "FAIL"} ${name}: ${bytes} bytes gzipped, limit ${limit}`);
  if (!passed) process.exitCode = 1;
}
