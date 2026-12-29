# ADR-015: Release and rollback

Status: proposed
Date: 2026-12-28

## Context

A new version is an image with one model ([ADR-014](014-online-serving.md)). Kubernetes finds one that never gets ready. It
does not find one that is ready and answers wrong, and two such cases are possible today:

- The store is not part of `/readyz`, so a pod with a wrong store address is ready and answers 503 to everything
- The digest covers only the files of the model, so a package written with other thresholds is ready and takes other
  decisions

## Options

To know that a version answers right:

1. Trust `/readyz`. It misses both cases
2. Ask the image for its own expected answers. A version with wrong thresholds would agree with itself
3. Write the expected answers when the model is packed, with the code of the batch, and keep them outside the image

To release and go back:

1. Helm and one command. The check runs after the new pods have traffic
2. Argo CD and Argo Rollouts, with a canary. The check runs with part of the traffic, and two more controllers are needed

For the origin that Argo CD reads:

1. GitHub. The tests need commits of bad versions, which would dirty the history of `main`, and CI would depend on the network
2. A small Git server inside the cluster
3. The chart in the local registry. Its history is not in Git

## Decision

The owner approved these on 2026-12-28. This record stays proposed until the tasks of the [plan](../plans/phase-5.md)
measure them.

- **Expected answers.** Option 3. `registry.pack` writes them beside the package, with the digest and both thresholds. They
  come from made-up transactions, each the first one of a card that the store never has
- **Chosen by score.** For each decision, the lowest score, the highest and two between them, from a fixed list of
  combinations. So the closest ones to each threshold are always there, and a moved threshold or model is noticed. Scores
  within 1e-5 of a threshold are left out, because the parity of ADR-014 allows 1e-6 and they could get either decision
- **Every decision.** A model that does not give one of the decisions that its thresholds allow is not packed. Without an
  example, a version that lost that decision would pass
- **Profiles.** Option 1 is the default, because the core has to work on one machine ([ADR-008](008-local-first.md)).
  Option 2 is an optional GitOps profile, in a namespace of its own
- **Origin.** Option 2, with GitHub as a setting
- **Canary.** The traffic is divided by the number of pods, without a service mesh. With four pods each step is 25%
- **Check before the traffic.** Without a traffic router, a pod of the canary gets requests as soon as it is ready. So the first
  step is an experiment of Argo Rollouts, with one pod that the Service does not reach. The check finds the pods in Kubernetes by
  the hash of their template, because the names of a Service can still point to old pods
- **Going back by readiness.** Helm does it with `--rollback-on-failure`, and `tools/release.py` then checks in the cluster
  that the old version is really back. A release holds a port of this machine that its Helm inherits, so a killed one never
  runs together with the next
- **One image for each commit and package.** Two builds of the same files have different digests, which would replace the pods
  for nothing. So the image gets a tag with both, only to be found again, and is still used by its digest
- **Expected answers in the chart.** The file goes to the cluster with its version, outside the image, and comes back with it.
  So after a rollback the old version is compared with its own answers. Helm keeps a mark on each revision that passed
- **What is judged.** Status, score, decision, thresholds and digest. The time is recorded and not judged
- **When it is judged.** A wrong answer is final. A pod that does not answer is asked again, at most twice, because one late
  read of the store is not a bad version. If it still cannot read the store, the old version is asked the same. When neither
  can, the check says so and does not blame the new one, and the release does not pass either

## Consequences

- Task 3 uses the number of pods, the CPU and the memory that the chart has today, with the limits of ADR-014. The number of
  pods and the CPU have to be reviewed after task 9 of [Phase 4](../plans/phase-4.md), which measures them under load
- In the default profile a wrong version has traffic while it is checked. Only the canary limits how much
- The batch and the service share the code of the features, so an error in that code gives the same wrong answer in both.
  The tests of the features protect it
- Every card in the check is new, so it does not notice a wrong history
- The file and the package are two files. Whoever releases has to compare the digest and the thresholds of both first
- After a rollback by Argo Rollouts, Git still asks for the bad version until someone reverts the commit
- Review what is judged when Phase 6 brings Prometheus. The error rate and the P95 of real traffic have to enter then

## Evidence

The expected answers, the check and both ways back are in tasks 1 to 4 of the [plan](../plans/phase-5.md). In the default
profile a wrong version gave wrong answers for 16 to 18 seconds before the old one was back, in CI with the small model. With the
canary, the wrong versions of the same tests were refused before they had traffic (task 9). Tasks 6 and 10 will confirm or refute
the rest.
