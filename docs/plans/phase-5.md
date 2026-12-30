# Phase 5: deployment automation

Goal: a new version is deployed by one command, and a deliberately unhealthy one is rolled back without anyone deciding.
The cluster, the Helm chart and metrics-server come from task 8 of [Phase 4](phase-4.md), and the limits from
[ADR-014](../adr/014-online-serving.md). The design and its limits are in [ADR-015](../adr/015-release-and-rollback.md).
Paths start at the root of the repository.

## Two kinds of unhealthy

- **Not ready.** The pod never passes `/readyz`, because of a broken package, a wrong setting or a model that does not
  give its expected score. It gets no traffic. Today the old pods go on answering, but Helm keeps the failed release and
  the broken pod keeps trying, so nothing is rolled back yet
- **Ready and wrong.** `/readyz` passes and `POST /v1/predictions` does not work. Two real cases are in the code of today.
  The store is not part of `/readyz`, so a pod with a wrong store address is ready and answers 503 to everything. And the
  digest covers only the model files, so a package written with other thresholds is ready and takes other decisions

The first is found by Kubernetes. The second needs someone to ask for predictions and to know the right answers.

## Tasks

- [x] **1. Decision and expected answers.** `docs/adr/`, `src/fraud_platform/registry/`. ADR-015 with the decisions below.
  When a version is packed, a second file gets made-up transactions with the score and decision that the batch code gives
  them, the digest of the model and both thresholds. It stays outside the image, because a version cannot be the witness
  of itself. The cards are ones that the store never has.
  Check: the file has every decision that the thresholds allow. Another model or another threshold gives a file that does
  not match, and no row comes from the dataset.
  Evidence: `tests/unit/test_expected.py` and `tests/unit/test_champion.py`. On 2026-12-28 the packed champion got 12
  answers, 4 of each decision, in 0.6 s. The code of the service gave exactly the same scores and decisions. The closest
  scores are 1.1e-5 from the review threshold and 1.1e-4 from the decline one. This was without the HTTP service, the image
  or the store, which are task 2.
- [x] **2. Release check.** `tools/`, `deploy/`. A small program in an image of its own asks each new pod directly for the
  predictions of task 1, and compares status, score, decision, thresholds and digest, with the parity of ADR-014. It also
  asks the old version, to tell a bad version from a store that is down for both. It has a time limit and writes the reason.
  Check: it passes on a good version and fails on each case of "ready and wrong", on a pod that stops answering and on an
  old pod in the place of a new one. With the store down it says that, and not that the version is bad.
  Evidence: `tests/unit/test_release_check.py` and the six tests of the check in `tests/cluster/test_cluster.py`, on
  2026-12-28. In the local cluster, with the packed champion and the default limits, it passed on two pods with 24 answers in
  0.5 s, about 7 s with the Job. A wrong store address was found in 2.2 s. After a complete rolling update there is no old pod
  to ask, and then a store problem is `unknown`. So task 4 has to ask the old version again after it goes back.
- [x] **3. Release and rollback by readiness.** `tools/release.py`, `tools/cluster.py`, `pyproject.toml`. One command takes
  the champion, packs it, builds the image and upgrades the chart by digest, with the option of Helm that goes back on a
  failure. It runs from a clean `main` equal to `origin/main`, as the promotion does, and one at a time.
  Check: a new version replaces the old one. A broken package and a wrong setting each go back to the last digest, with no
  broken pod left, exit code 1 and every prediction during it answered. Running it twice with the same commit and model
  changes nothing, and a release that was killed halfway can be run again. The first release has nothing to go back to, and says so.
  Evidence: `tests/unit/test_release.py` and `tests/cluster/test_rollback.py`, on 2026-12-28. The broken package and the wrong
  setting went back to the same pods, and every prediction during it was answered with 200. So was every one while a release
  was killed and run again. From a clean clone, `poe release` put the packed champion in the cluster in 59 s, and a second run
  took 16 s and kept both pods. The traffic was one client, and not a load. A wrong version that is ready is task 4.
- [x] **4. Rollback by the answers.** `tools/release.py`, `tests/cluster/`. After the pods are ready the command runs the
  release check, and goes back if it fails. Then it checks again that the old version answers. In this profile the wrong
  version already has traffic while it is checked, so the time and the number of wrong answers are measured.
  Check: the wrong store address and the wrong thresholds are each rolled back. If the rollback itself fails, the command
  says so and never reports success. A rollback does not bring back keys that were replaced.
  Evidence: `tests/unit/test_release.py` and `tests/cluster/test_rollback.py`, in the CI job `cluster` on 2026-12-28, with the
  small model and one client. Both versions were rolled back, and the old one gave its expected answers again. The wrong store
  address gave 216 wrong answers in 17.5 s, and the wrong thresholds 183 in 15.9 s, from the first wrong one to the last. A
  way back that fails is only in the unit tests. This was not run with the packed champion.
- [x] **5. Record and served version.** `tools/release.py`, `src/fraud_platform/serving/`, `docs/prediction-api.md`. Each
  attempt leaves a JSON file with its commit, digests, checks, events, times and result, also when it fails. The served
  version is read from the running pods and never from the champion of the registry. This is the source that
  F3 of the [console](console.md) waits for, and the page itself stays there.
  Check: a test checks the format. After a rollback the record says which version was tried and which one answers, and the
  second is equal to what every pod says. No key and no value of a request is in the file.
  Evidence: `tests/unit/test_release_record.py`, `tests/unit/test_release.py` and `tests/cluster/test_rollback.py`, in CI on
  2026-12-29. After a broken package and after wrong thresholds, the record had the version that was tried, and its served
  version had the thresholds and the digest that every pod gave in a prediction. This was with the small model. The record of
  a killed release is only in the unit tests, and `poe release` was not run with the packed champion.
- [ ] **6. Scaling during a release.** `deploy/fraud-api/`, `tests/cluster/`. metrics-server and the HorizontalPodAutoscaler
  already exist, and task 9 of Phase 4 shows them adding pods. Here they meet a release: under load, with more pods than
  the minimum, one version enters and another is rolled back.
  Check: neither the release nor the rollback takes the pods back to the minimum during the load, and the failures stay
  under the limit of ADR-014 for a rolling update. With metrics-server stopped the number of pods stays and a release works.
  So far: `tests/cluster/test_release_scaling.py`, in the part `scaling` of the CI job `cluster` on 2026-12-29 (run 52632459337), with
  the small model, 50 predictions per second and four pods, where the minimum is two. During a release, a rollback of wrong
  thresholds and a release with metrics-server stopped there were never fewer than four ready pods, and no prediction failed, of
  1,365, 2,915 and 1,428. The rollback had 1,274 wrong answers, because the wrong version gets traffic before its check. The
  scaling asked for more pods with a target of 20m of CPU and not with the default. In a branch where a release could remove two
  pods at once, the three tests failed with two ready pods (run 52636113853). With a fixed number of pods in the chart, Helm
  refused the release (run 52635293685). The number of pods and the CPU wait for task 9 of Phase 4.
- [x] **7. Linux in CI.** `.github/workflows/ci.yml`, `tests/cluster/`. The job `cluster` already runs kind on Linux. It gets
  one good release, one rollback of each kind and the records as an artifact, with the small model.
  Check: the job fails if either rollback is turned off, which is shown once in a branch. It stays under 15 minutes.
  Evidence: runs of `ci.yml` on 2026-12-29. The job had grown to 18 minutes, so it has two parts, each with its own cluster and a
  limit of 15 minutes. In run 52554572226 `release` took 9 min 13 s with 8 tests, and `service` 12 min 22 s with the other 32. The
  artifact `release-records` had 17 records, with the good releases and the rollbacks of both kinds. Without the rollback by
  readiness 4 tests failed (run 52554543826), and without the one by the answers 2 failed (run 52554545802).
- [x] **8. GitOps profile.** `deploy/gitops/`, `deploy/versions.yaml`, `tools/cluster.py`. Optional, with Argo CD and Argo
  Rollouts installed by a command, pinned by version and checksum. Argo CD applies the same chart from Git, and the
  image digest is a line in Git. The keys stay out of Git. The profile has its own namespace, so Helm and Argo CD never
  manage the same objects.
  Check: from an empty cluster, one command brings it up. A commit with a new digest is deployed without another command,
  and a change made by hand is undone. The number of pods, which belongs to the scaling, is not. Without the profile the
  chart gives exactly the objects of today.
  Evidence: `tests/unit/test_gitops.py` and `tests/cluster/test_gitops_profile.py`, in the part `gitops` of the CI job `cluster`
  on 2026-12-29 (run 52567077646), with the small model. Every prediction was answered with 200 while a commit replaced the
  version. A changed field and a deleted object came back, and the three pods stayed. The chart has no change. After the tests
  the pods of Argo used about 185 MiB, in one reading. `poe gitops` was not run with the packed champion. GitHub as the origin,
  which ADR-015 has as a setting, is not done and stays for task 11.
- [ ] **9. Canary with analysis.** `deploy/fraud-api/`, `deploy/gitops/`, `tests/`. With the profile on, the chart gives a
  Rollout in the place of the Deployment, with the same pod. An AnalysisTemplate runs the release check of task 2 as a Job
  against the canary pods, before the first step and at each one. The scaling points to the Rollout.
  Check: a good version reaches 100%. Both cases of "ready and wrong" and a broken package are aborted, and the old
  version gets all the traffic without a command. Wrong answers are counted and compared with task 4. After an abort during
  a load the old version has enough pods, because the documentation warns that they may need to be scaled by hand.
- [ ] **10. Git after a rollback.** `docs/`, `tests/`. Argo Rollouts does not write to Git. After an abort Git still asks for
  the bad version and Argo CD shows it as degraded. A runbook has the steps, which are to revert the commit and confirm.
  Check: the bad version does not come back by itself, also after the controllers restart. The revert brings everything
  to healthy without replacing the good pods. The profile runs in a CI job of its own, on Linux.
- [ ] **11. Decision and demonstration.** `docs/`, `README.md`, `CONTRIBUTING.md`. Confirm or change ADR-015 with the results,
  and say which profile is the default. GitHub as an origin of the GitOps profile is decided here, and done if it stays.
  Check: from a clean clone the documented commands deploy a new version and roll back one of each kind. The exit criterion
  of the [roadmap](../ROADMAP.md) points to the record of both.

## Order

1. Task 1, then 2, 3, 4 and 5, one after the other. They already meet the exit criterion on one machine.
2. Tasks 6 and 7, side by side.
3. Tasks 8, 9 and 10, one after the other, then 11.

The owner decided on 2026-12-28 not to wait for Phase 4 to close. Task 3 uses the limits that ADR-014 has now, and the number of
pods and the CPU are reviewed after task 9 of Phase 4. Task 6 still needs its results.
Tasks 3, 7, 8 and 10 change the tool settings or a workflow, so they wait for the owner to add `gate-change`.

## Decisions

The owner approved the four proposals on 2026-12-28.

1. **Default profile.** Proposed: Helm and `tools/release.py`, with Argo as an optional profile. The core has to work on one
   machine ([ADR-008](../adr/008-local-first.md)), and Argo adds two controllers. The price is that the default profile
   finds a wrong version only after it has traffic, and only the canary limits how much
2. **Where Argo CD reads from.** Proposed: a small Git server inside the cluster for tests and the demonstration, with
   GitHub as a setting. The tests need commits of bad versions, which would dirty the history of `main`, and CI should not
   depend on the network or on a credential for them. The chart in the local registry is the other option, but its history
   is not in Git, and the documentation of Argo CD does not say that it accepts a registry without TLS
3. **Canary without a service mesh.** Proposed: divide the traffic by the number of pods. With four pods the smallest step is
   one in four, or 25%. A smaller step needs a traffic router, which is one more thing to run
4. **What the analysis judges.** Proposed: status, score, decision, thresholds and digest. The time is recorded and not
   judged, because a few requests say little about P95. Trigger to review it: when Phase 6 brings Prometheus, the analysis
   also has to judge the error rate and the P95 of real traffic

## Risks

- **Argo CD cannot roll back with automatic sync on**, so in that profile going back is always a commit
- **A check with made-up cards does not cover a wrong history.** Every card in it is new. Known cards stay with the tests of
  task 7 of Phase 4, and the drift of real answers belongs to Phase 6
- **Memory and time.** Argo CD and Argo Rollouts share one node with the service. Task 8 measures what they use before task 9
  starts. No release runs during an official benchmark
- **The image has the model**, so it stays in the registry of this machine. CI releases only the small model

## What was checked for this plan

On 2026-12-28, by reading the code and the documentation. Nothing was installed or run:

- `is_ready` in `serving/scorer.py` leaves the store out, and `digest_of` in `registry/package.py` is called only on the
  model files. The thresholds have a checksum, but in the same file, so a package written again with others is valid
- `release` in `tools/cluster.py` waits for the new pods and fails with their logs. It does not roll back
- Helm 4 has `--rollback-on-failure` in the place of `--atomic`, and `helm rollback` goes to the previous release
- Argo CD 3.6 lists Kubernetes 1.37 as tested, and Argo Rollouts 1.11.0 runs its own tests on it. Our node is 1.37.0
- An analysis can be a Kubernetes Job, which passes with exit code 0, so it does not need Prometheus. A failed one aborts
  the rollout and sets the weight of the canary to zero
- The CI job `cluster` took 5 to 6 minutes in its last five complete runs

Not checked: how an analysis gets the address of the canary pods without a traffic router, and how much memory both
controllers use. Tasks 8 and 9 start with them.

## Not in this phase

- Automatic release after a promotion. A person starts it, and Phase 6 decides if retraining may
- Prometheus, alerts, delayed labels and rollback by the quality of real decisions belong to Phase 6
- The deployments page and the image of the console, which are F3 of the console
- Cloud, more than one node, service mesh, TLS and access from outside this machine
