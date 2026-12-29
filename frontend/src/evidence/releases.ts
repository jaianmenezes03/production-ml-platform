import * as z from "zod/mini";
import { commit, sha256 } from "./schema";

const count = z.int().check(z.nonnegative());
const seconds = z.number().check(z.nonnegative());
const image = z.string().check(z.regex(/^sha256:[0-9a-f]{64}$/));
const threshold = z.nullable(z.number().check(z.minimum(0), z.maximum(1)));

/** Without a digest the pod did not say its version. With one, a null threshold is off. */
const version = z.strictObject({
  image,
  model_version: z.nullable(z.int().check(z.positive())),
  model_digest: z.nullable(sha256),
  review_threshold: threshold,
  decline_threshold: threshold,
});

const same = (one: ReleaseVersion, other: ReleaseVersion): boolean =>
  one.image === other.image &&
  one.model_version === other.model_version &&
  one.model_digest === other.model_digest &&
  one.review_threshold === other.review_threshold &&
  one.decline_threshold === other.decline_threshold;

const release = z
  .strictObject({
    started_at: z.iso.datetime({ precision: 0 }),
    id: z.string().check(z.regex(/^[0-9a-f]{32}$/)),
    seconds,
    commit: z.nullable(commit),
    result: z.enum(["unfinished", "refused", "released", "went_back", "removed", "failed"]),
    tried: z.nullable(version),
    served: z.nullable(version),
    // Null means that nobody asked them, and an empty list that there was none.
    pods: z.nullable(z.array(z.strictObject({ name: z.string(), version }))),
    checks: z.array(
      z.strictObject({
        image,
        verdict: z.enum(["good", "bad", "shared", "unknown"]),
        reason: z.string(),
        seconds,
        pods: z.array(
          z.strictObject({ right: count, tried_again: count, slowest_milliseconds: seconds }),
        ),
      }),
    ),
    events: z.array(
      z.strictObject({
        step: z.enum([
          "packed",
          "check_built",
          "recovering",
          "upgrading",
          "ready",
          "not_ready",
          "answers_right",
          "answers_wrong",
          "going_back",
          "back",
        ]),
        seconds,
      }),
    ),
  })
  .check(
    z.refine(({ served, pods }) => {
      const [first, ...others] = pods ?? [];
      const agreed = first !== undefined && others.every((pod) => same(pod.version, first.version));
      return agreed ? served !== null && same(served, first.version) : served === null;
    }, "The served version is not the one of its pods"),
  );

/** The file that `tools/export_releases.py` writes, with the newest release first. */
export const releasesSchema = z
  .strictObject({
    kind: z.literal("fraud-platform-releases"),
    schema_version: z.literal(1),
    releases: z.array(release),
  })
  .check(
    z.refine(
      ({ releases }) => new Set(releases.map(({ id }) => id)).size === releases.length,
      "A release is repeated",
    ),
    z.refine(
      ({ releases }) =>
        releases.every((item, index) => {
          const newer = releases[index - 1];
          return newer === undefined || newer.started_at >= item.started_at;
        }),
      "The releases are out of order",
    ),
  );

export type ReleaseVersion = z.infer<typeof version>;
export type ReleaseRecord = z.infer<typeof release>;
export type Releases = z.infer<typeof releasesSchema>;
