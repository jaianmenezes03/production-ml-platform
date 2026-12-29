import type { ReleaseOrigin, ReleaseRecord, ReleaseVersion } from "@/evidence/releases";
import { formatFixed, formatThreshold } from "@/lib/format";

type Tone = "passed" | "blocked" | "attention" | "neutral" | "rose";

export const RESULTS: Record<ReleaseRecord["result"], { label: string; tone: Tone; text: string }> =
  {
    released: {
      label: "Released",
      tone: "passed",
      text: "The new version gave its expected answers, and stayed.",
    },
    went_back: {
      label: "Rolled back",
      tone: "rose",
      text: "The version that was tried did not stay, and the old one came back.",
    },
    removed: {
      label: "Removed",
      tone: "rose",
      text: "It was the first release, so there was no version to go back to.",
    },
    refused: {
      label: "Refused",
      tone: "attention",
      text: "It stopped before the cluster changed.",
    },
    failed: {
      label: "Failed",
      tone: "blocked",
      text: "It stopped halfway, or the way back failed. Only the pods can say what was left.",
    },
    unfinished: {
      label: "Not finished",
      tone: "attention",
      text: "The record has no end. The release was killed, or was still running.",
    },
  };

export const STEPS: Record<
  ReleaseRecord["events"][number]["step"],
  { label: string; problem?: true }
> = {
  packed: { label: "The image with the model was ready" },
  check_built: { label: "The release check was built" },
  recovering: { label: "Looked for a version to go back to" },
  upgrading: { label: "The new pods started to enter" },
  ready: { label: "The new pods were ready" },
  not_ready: { label: "The new pods did not get ready", problem: true },
  answers_right: { label: "The new pods gave the expected answers" },
  answers_wrong: { label: "The new pods did not pass the release check", problem: true },
  going_back: { label: "The way back started", problem: true },
  back: { label: "The old version was back" },
};

export const VERDICTS: Record<
  ReleaseRecord["checks"][number]["verdict"],
  { label: string; tone: Tone }
> = {
  good: { label: "Good", tone: "passed" },
  bad: { label: "Bad", tone: "blocked" },
  shared: { label: "Same problem in both versions", tone: "attention" },
  unknown: { label: "Not known", tone: "attention" },
};

export const CAUSES: Record<NonNullable<ReleaseRecord["failure"]>["cause"], string> = {
  setting: "A setting of the service",
  package: "The package of the model",
  store: "The new pods could not read the store",
  answers: "The answers of the new pods",
  unknown: "Not known here",
};

/** `test_a_broken_package_goes_back` is "a broken package goes back". */
export const testText = (test: string): string => test.replace(/^test_/, "").replaceAll("_", " ");

/**
 * Only the first check can be of the version that was tried, and only when its pods got ready. The
 * image is not enough, because a release with another setting has the image of the old version.
 */
export function isCheckOfTried({ tried, checks, events }: ReleaseRecord, index: number): boolean {
  const check = checks[index];
  if (check === undefined || check.image !== tried?.image || index > 0) return false;
  const did = (name: (typeof events)[number]["step"]) => events.some(({ step }) => step === name);
  return !did("not_ready") && !(did("answers_wrong") && check.verdict === "good");
}

export const formatSeconds = (value: number): string => `${formatFixed(value, 1)} s`;

export const modelText = (
  { model_version, model_digest }: ReleaseVersion,
  { kind }: ReleaseOrigin,
): string => {
  if (model_version !== null) return `Version ${model_version}`;
  if (model_digest === null) return "Not answered";
  return kind === "ci_test" ? "Small test model" : "Number not recorded";
};

/** Null is a decision that is off only when the version was read. */
export const thresholdText = (version: ReleaseVersion, value: number | null): string =>
  version.model_digest === null ? "Not answered" : formatThreshold(value ?? "off");

export interface Reading {
  release: ReleaseRecord;
  pods: NonNullable<ReleaseRecord["pods"]>;
  /** A newer release changed the cluster, or could have, and did not read the pods. */
  outdated: boolean;
}

/** The newest time that the pods were read. A refused release changed nothing, and a test has its own cluster. */
export function lastReading(releases: ReleaseRecord[]): Reading | null {
  let outdated = false;
  for (const release of releases.filter(({ origin }) => origin.kind === "release")) {
    if (release.pods !== null) return { release, pods: release.pods, outdated };
    if (release.result !== "refused") outdated = true;
  }
  return null;
}
