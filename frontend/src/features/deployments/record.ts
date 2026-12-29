import type { ReleaseRecord, ReleaseVersion } from "@/evidence/releases";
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
  packed: { label: "The champion was packed in an image" },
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

export const formatSeconds = (value: number): string => `${formatFixed(value, 1)} s`;

export const modelText = ({ model_version, model_digest }: ReleaseVersion): string => {
  if (model_version !== null) return `Version ${model_version}`;
  return model_digest === null ? "Not answered" : "Number not recorded";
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

/** The newest time that the pods were read. A refused release changed nothing. */
export function lastReading(releases: ReleaseRecord[]): Reading | null {
  let outdated = false;
  for (const release of releases) {
    if (release.pods !== null) return { release, pods: release.pods, outdated };
    if (release.result !== "refused") outdated = true;
  }
  return null;
}
