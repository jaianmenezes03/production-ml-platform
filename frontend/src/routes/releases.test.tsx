import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { releasesSchema, type ReleaseRecord, type ReleaseVersion } from "@/evidence/releases";
import { recordedHistory, recordedReleases } from "@/test/history";
import { OLD, releaseRecord, TRIED } from "@/test/releases";
import { answer, openPage } from "@/test/render";

const fileWith = (releases: ReleaseRecord[]) => ({ ...recordedReleases(), releases });

function openWith(releases: ReleaseRecord[], search = "") {
  const opened = openPage(`/deployments${search}`);
  opened.fetchFile.mockImplementation(() => Promise.resolve(answer(fileWith(releases))));
  return opened;
}

const region = (name: string) => screen.findByRole("region", { name });
const row = (table: HTMLElement, name: string) =>
  within(within(table).getByRole("rowheader", { name }).closest("tr") as HTMLElement)
    .getAllByRole("cell")
    .map((cell) => cell.textContent);

test("without a record the page says it, and names no version", async () => {
  openWith([]);
  expect(await region("Releases")).toHaveTextContent("No release was recorded yet");
  const [bar] = screen.getAllByRole("banner");
  expect(bar).toHaveTextContent("No release recorded");
  expect(bar).not.toHaveTextContent("Historical");
  expect(screen.getByRole("main")).not.toHaveTextContent(/version \d/i);
});

test("a rollback says which version was tried and which one answers", async () => {
  openWith([releaseRecord()]);
  expect(await region("How it ended")).toHaveTextContent("Rolled back");
  const versions = await region("Tried and served, table");
  expect(row(versions, "Model")).toEqual(["Version 7", "Version 1"]);
  expect(row(versions, "Model digest")).toEqual([TRIED.model_digest, OLD.model_digest]);
  expect(row(versions, "Image")).toEqual([TRIED.image, OLD.image]);
  expect(row(versions, "Review from")).toEqual(["0.3000", "0.2000"]);
  // The old version has this decision turned off, which is not a missing value.
  expect(row(versions, "Decline from")).toEqual(["0.9000", "Off"]);
  expect(await region("Served at the last reading")).toHaveTextContent("ModelVersion 1");
});

test("the served version is the one of the record, and not the champion", async () => {
  // The champion of the committed file is version 1.
  const served = { ...TRIED, model_version: 5 };
  const { fetchFile } = openWith([
    releaseRecord({
      result: "released",
      tried: served,
      served,
      pods: [{ name: "one", version: served }],
    }),
  ]);
  expect(await region("Served at the last reading")).toHaveTextContent("ModelVersion 5");
  expect(screen.getByRole("main")).not.toHaveTextContent("Version 1");
  // Only the file with the releases, and not the one with the registry.
  expect(fetchFile).toHaveBeenCalledTimes(1);
});

test("the steps and the checks are the recorded ones", async () => {
  openWith([releaseRecord()]);
  const steps = await screen.findByRole("list", { name: "Steps of the release" });
  expect(
    within(steps)
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual([
    "20.0 sThe image with the model was ready",
    "61.3 sThe new pods did not pass the release check",
    "94.0 sThe old version was back",
  ]);
  const checks = await region("Release checks, table");
  expect(row(checks, "Tried")).toEqual([
    "Bad",
    "the thresholds are not the expected ones",
    "0",
    "31 ms",
    "0.5 s",
  ]);
  expect(row(checks, "Old")).toEqual([
    "Good",
    "Every new pod gave the expected answers",
    "40",
    "23 ms",
    "1.5 s",
  ]);
});

test.each([
  ["were not read", null, "The pods were not read"],
  ["were all gone", [], "No pod was ready"],
  [
    "say different versions",
    [
      { name: "one", version: OLD },
      { name: "two", version: TRIED },
    ],
    "The pods did not agree",
  ],
])("pods that %s give no served version", async (_, pods, text) => {
  openWith([releaseRecord({ result: "failed", served: null, pods })]);
  const versions = await region("Tried and served, table");
  expect(row(versions, "Model")).toEqual(["Version 7", text]);
});

test("a pod that did not say its version is not shown with its decisions off", async () => {
  const silent = {
    image: OLD.image,
    model_version: null,
    model_digest: null,
    review_threshold: null,
    decline_threshold: null,
  };
  openWith([releaseRecord({ served: silent, pods: [{ name: "one", version: silent }] })]);
  const versions = await region("Tried and served, table");
  for (const name of ["Model", "Model digest", "Review from", "Decline from"]) {
    expect(row(versions, name)[1]).toBe("Not answered");
  }
  expect(row(await region("Pods at the end, table"), "one")).toEqual([
    "Not answered",
    "Not answered",
    "Not answered",
  ]);
});

const EARLIER = releaseRecord({
  id: "2".repeat(32),
  started_at: "2027-01-01T00:00:00Z",
  result: "released",
});

test.each([
  // A release that was killed can have changed the cluster, and a refused one did not.
  ["unfinished", true],
  ["failed", true],
  ["refused", false],
] as const)("after a release that is %s, the last reading is old: %s", async (result, old) => {
  const later = releaseRecord({
    result,
    tried: null,
    served: null,
    pods: null,
    checks: [],
    events: [],
  });
  openWith([later, EARLIER]);
  const reading = await region("Served at the last reading");
  expect(reading).toHaveTextContent("Started 2027-01-01 00:00 UTC");
  expect(reading.textContent.includes("can be out of date")).toBe(old);
  expect(await region("Release checks")).toHaveTextContent("not the same as passing");
  expect(await region("Steps")).toHaveTextContent("It stopped before the first step");
});

test("a release that was never packed has no link to its commit", async () => {
  openWith([releaseRecord({ result: "refused", tried: null, served: null, pods: null }), EARLIER]);
  const outcome = await region("How it ended");
  expect(outcome).toHaveTextContent("c".repeat(40));
  expect(within(outcome).queryByRole("link")).not.toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("Release"), EARLIER.id);
  expect(within(await region("How it ended")).getByRole("link")).toHaveAttribute(
    "href",
    expect.stringMatching(/\/commit\/c{40}$/),
  );
});

test("the chosen release goes to the address, and does not change the last reading", async () => {
  const { router } = openWith([releaseRecord(), EARLIER]);
  await userEvent.selectOptions(await screen.findByLabelText("Release"), EARLIER.id);
  expect(router.state.location.search).toBe(`?release=${EARLIER.id}`);
  expect(await region("How it ended")).toHaveTextContent("Released");
  expect(await region("Served at the last reading")).toHaveTextContent(
    "Started 2027-01-02 03:04 UTC",
  );
});

test("text of a check is shown as text", async () => {
  const [check] = releaseRecord().checks;
  if (check === undefined) throw new Error("The record has no check");
  openWith([releaseRecord({ checks: [{ ...check, reason: "<img src=x onerror=alert(1)>" }] })]);
  expect(await screen.findByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
  expect(screen.queryByRole("img")).not.toBeInTheDocument();
});

test.each([
  ["another served version", [releaseRecord({ served: TRIED })]],
  ["a served version that no pod said", [releaseRecord({ pods: null })]],
  ["pods that agree and no served version", [releaseRecord({ served: null })]],
  ["a repeated release", [releaseRecord(), releaseRecord()]],
  ["the oldest release first", [EARLIER, releaseRecord()]],
])("a file with %s is refused", (_, releases) => {
  expect(releasesSchema.safeParse(fileWith([releaseRecord(), EARLIER])).success).toBe(true);
  expect(releasesSchema.safeParse(fileWith(releases)).success).toBe(false);
});

const SMALL: ReleaseVersion = { ...OLD, model_version: null };
const FROM_CI = {
  kind: "ci_test",
  run_url: "https://github.com/jaianmenezes03/production-ml-platform/actions/runs/5",
  test: "test_a_wrong_setting_goes_back",
  model: "Small test model, trained on made-up rows",
} as const;
const SETTING = "FRAUD_API_BURST: Input should be greater than or equal to 1";

/** The image of the old version with a wrong setting. Only the old version could be checked. */
const wrongSetting = () =>
  releaseRecord({
    origin: FROM_CI,
    tried: SMALL,
    served: SMALL,
    pods: [{ name: "one", version: SMALL }],
    checks: releaseRecord().checks.filter(({ image }) => image === OLD.image),
    events: [
      { step: "not_ready", seconds: 46 },
      { step: "back", seconds: 51 },
    ],
    failure: { cause: "setting", text: SETTING },
  });

test("a test of CI says where it comes from, and names no version", async () => {
  openWith([wrongSetting()]);
  const notice = await region("This release is a test");
  expect(notice).toHaveTextContent("Small test model, trained on made-up rows");
  expect(notice).toHaveTextContent("a wrong setting goes back");
  expect(within(notice).getByRole("link")).toHaveAttribute("href", FROM_CI.run_url);
  expect(await region("Served at the last reading")).toHaveTextContent(
    "No release of the champion was recorded yet",
  );
  expect(row(await region("Tried and served, table"), "Model")).toEqual([
    "Small test model",
    "Small test model",
  ]);
  expect(screen.getByRole("main")).not.toHaveTextContent(/version \d/i);
  expect(screen.getAllByRole("banner")[0]).toHaveTextContent("CI test");
});

test("a wrong setting says what failed, and that the image did not", async () => {
  openWith([wrongSetting()]);
  const outcome = await region("How it ended");
  expect(outcome).toHaveTextContent("A setting of the service");
  expect(outcome).toHaveTextContent(SETTING);
  expect(await region("Tried and served")).toHaveTextContent("Both have the same image");
  // The images are equal, and the check is still the one of the old version.
  const checks = await region("Release checks, table");
  expect(within(checks).getByRole("rowheader", { name: "Old" })).toBeInTheDocument();
  expect(within(checks).queryByRole("rowheader", { name: "Tried" })).not.toBeInTheDocument();
});

test("with the same image, the check that failed is the one that was tried", async () => {
  const [bad, good] = releaseRecord().checks;
  if (bad === undefined || good === undefined) throw new Error("The record has two checks");
  const checks = [{ ...bad, image: OLD.image }, good];
  openWith([releaseRecord({ tried: OLD, checks })]);
  const table = await region("Release checks, table");
  expect(row(table, "Tried")[0]).toBe("Bad");
  expect(row(table, "Old")[0]).toBe("Good");
});

test("a reason that cannot be published is not left out in silence", async () => {
  openWith([releaseRecord({ failure: { cause: "unknown", text: null } })]);
  expect(await region("How it ended")).toHaveTextContent("it stays in the record");
});

test("a test never says what is serving after a release of the champion", async () => {
  openWith([wrongSetting(), EARLIER]);
  const reading = await region("Served at the last reading");
  expect(reading).toHaveTextContent("ModelVersion 1");
  expect(reading).toHaveTextContent("Started 2027-01-01 00:00 UTC");
  expect(reading).not.toHaveTextContent("can be out of date");
});

test("the committed release of the champion shows what its pods said", async () => {
  const { releases } = recordedReleases();
  const [champion, ...others] = releases.filter(({ origin }) => origin.kind === "release");
  if (!champion?.served) throw new Error("The file has no release of the champion");
  expect(others).toEqual([]);
  const { model_version: number, model_digest: digest } = champion.served;
  expect(recordedHistory().versions).toContainEqual(
    expect.objectContaining({ version: number, digest }),
  );
  openWith(releases, `?release=${champion.id}`);
  const said = `Version ${String(number)}`;
  expect(await region("Served at the last reading")).toHaveTextContent(`Model${said}`);
  const pods = await region("Pods at the end, table");
  expect(champion.pods).toHaveLength(2);
  for (const { name } of champion.pods ?? []) expect(row(pods, name)[0]).toBe(said);
  expect(screen.queryByRole("region", { name: "This release is a test" })).not.toBeInTheDocument();
});

test("a run of another repository is refused", () => {
  const other = { ...FROM_CI, run_url: "https://example.com/actions/runs/5" };
  expect(releasesSchema.safeParse(fileWith([releaseRecord({ origin: FROM_CI })])).success).toBe(
    true,
  );
  expect(releasesSchema.safeParse(fileWith([releaseRecord({ origin: other })])).success).toBe(
    false,
  );
});

test("every version of the committed file is in the registry, and each test says it", () => {
  const known = recordedHistory().versions.map(({ version }) => version);
  const { releases } = recordedReleases();
  expect(releases.length).toBeGreaterThan(0);
  for (const { tried, served, pods, origin } of releases) {
    for (const said of [tried, served, ...(pods ?? []).map(({ version }) => version)]) {
      if (said !== null && said.model_version !== null) expect(known).toContain(said.model_version);
    }
    if (origin.kind === "ci_test") expect(origin.run_url).toMatch(/\/actions\/runs\/\d+/);
  }
});
