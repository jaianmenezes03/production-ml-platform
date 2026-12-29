import type { ReleaseRecord, ReleaseVersion } from "@/evidence/releases";

/** Records in the format of `tools/release_record.py`. Nothing was released, and no build has them. */

export const OLD: ReleaseVersion = {
  image: `sha256:${"a".repeat(64)}`,
  model_version: 1,
  model_digest: "d".repeat(64),
  review_threshold: 0.2,
  decline_threshold: null,
};

export const TRIED: ReleaseVersion = {
  image: `sha256:${"b".repeat(64)}`,
  model_version: 7,
  model_digest: "e".repeat(64),
  review_threshold: 0.3,
  decline_threshold: 0.9,
};

export const releaseRecord = (changes: Partial<ReleaseRecord> = {}): ReleaseRecord => ({
  started_at: "2027-01-02T03:04:05Z",
  origin: { kind: "release" },
  id: "1".repeat(32),
  seconds: 95.25,
  commit: "c".repeat(40),
  result: "went_back",
  tried: TRIED,
  served: OLD,
  pods: [
    { name: "fraud-api-one", version: OLD },
    { name: "fraud-api-two", version: OLD },
  ],
  checks: [
    {
      image: TRIED.image,
      verdict: "bad",
      reason: "the thresholds are not the expected ones",
      seconds: 0.5,
      pods: [{ right: 0, tried_again: 0, slowest_milliseconds: 31.4 }],
    },
    {
      image: OLD.image,
      verdict: "good",
      reason: "Every new pod gave the expected answers",
      seconds: 1.5,
      pods: [{ right: 40, tried_again: 1, slowest_milliseconds: 22.6 }],
    },
  ],
  events: [
    { step: "packed", seconds: 20 },
    { step: "answers_wrong", seconds: 61.26 },
    { step: "back", seconds: 94 },
  ],
  failure: { cause: "answers", text: "the thresholds are not the expected ones" },
  ...changes,
});
