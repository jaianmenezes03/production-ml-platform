# Phase 8: portfolio

Goal: an independent engineer runs the platform, inspects experiments, calls inference and reproduces one benchmark.
Paths start at the root of the repository.

## What is defined and what is proposed

**Defined.** Only the goal above, which is the exit criterion of the [roadmap](../ROADMAP.md). Two other documents wait for
it. [ADR-008](../adr/008-local-first.md) has no evidence yet and says that the clean checkout run of this phase will confirm or
refute it. F7 of the [console](console.md) needs the same engineer to follow the journey there.

**Approved.** Everything else in this file, by the owner on 2026-12-28: the tasks, who counts as independent, the limits and
the order.

## The four parts of the goal

- **Runs the platform.** From a new clone to a service in the local cluster, only with the documented commands
- **Inspects experiments.** Follows one number of the [model card](../model-card.md) to its run, commit, data and gates
- **Calls inference.** Gets the right answer for a new card, a known card and an invalid request
- **Reproduces one benchmark.** Runs it on another machine and gets a clear answer about whether it agrees with ours

## Tasks

- [x] **1. Journey and first attempt.** `docs/journey.md`. One page with the steps of the four parts, in order, with what each one needs,
  how long it takes and how to know that it worked. It is followed once in a new clone, with empty stores and without
  correcting anything on the way, to find where it stops.
  Check: every step has its result and time, also the ones that failed. Each failure becomes a line in the task that
  corrects it, or a new task.
  Evidence: the table of the [first attempt](../journey.md#first-attempt), on 2026-12-29. It stopped at the package and at the
  release, both by MLflow on Windows, which is now in task 2, and at the benchmark, which is now in task 8. `poe check` was
  not run there, and another copy of the platform was running beside it.
- [x] **2. A champion of their own.** `docs/`, `CONTRIBUTING.md`, `src/fraud_platform/training/compare.py`. A new clone has no model,
  because models are never committed. The path goes from the data to the splits, an official run, a promotion and a package.
  Check: from an empty MLflow store the path ends with a package that the API accepts. The checksums of the splits are ours.
  Metrics and cost are compared with the model card, with a tolerance written before the run. A different digest is
  expected and explained. The test split stays closed.
  Found by task 1: on Windows the server of MLflow, with its default of 4 workers, leaves some connections without an
  answer, and then `registry.pack` and `poe release` fail. With `--workers 1` it did not happen. The training gave the metrics
  of the model card and another digest, so the page has to say both.
  Evidence: on 2026-12-29, in a new clone of `b933600` with an empty store, on the same machine as before. The three checksums
  are ours, XGBoost became the champion and the logistic regression was blocked by three gates. The package took 14 seconds
  the first time. The API was ready with it, gave the 12 expected answers and refused an invalid amount. Commit `b9eab81`
  wrote the tolerance of 1% before that training, and cost, PR-AUC and Brier score were equal to ours. With the
  requests that `registry.pack` makes, 4 workers lost 12 of 1,193 and one worker lost none of 3,602. Another machine is task 8.
- [x] **3. Histories without the whole replay.** `streaming/histories.py`, `tests/stack/test_load_histories.py`, `CONTRIBUTING.md`.
  A command that only loads the histories of the training split. Today that is the first step of the parity, which takes over an hour, so a new
  engineer could only ask about new cards.
  Check: the histories are equal to the batch, and running it twice changes nothing. A store with later histories is refused
  and not overwritten. The parity uses the same code and still passes.
  Evidence: on 2026-12-28, in a private store, the 983 cards of the training split were loaded in 20 seconds, and none the
  second time. 60 of them, chosen at random, were equal to adding every transaction one by one. After one card got a later
  transaction the command stopped and kept it. The test in the job `stack` of CI does the same with made-up cards, and
  the parity goes on from them.
- [x] **4. Inspecting experiments.** `docs/inspecting-experiments.md`. How to follow a number to its origin in two places: our results, in the file that
  the console shows, and theirs, in their own MLflow. Our MLflow store is not published, and the page says so.
  Check: the final cost, one blocked promotion and one benchmark are each followed to a run, a commit and checksums. Every
  link and full id on the way exists.
  Evidence: `tests/unit/test_inspecting_experiments.py` compares every id, checksum and value of the page with the committed
  files, for the three numbers. The page says that our MLflow store is not published.
- [x] **5. Reproducing a benchmark.** `tools/compare_benchmark.py`, `benchmarks/`, `docs/prediction-api.md`. The model benchmark writes to another
  file, and a command compares it with the committed one. It judges what should hold on any machine, which is the parity and
  the CPU of each runtime against the saved model. Milliseconds are shown and not judged.
  Check: the committed file never changes. A result with a changed decision fails, and so does one where the direct XGBoost
  is not faster. Another processor, CPU limit or commit is shown. The limits are written before the first run elsewhere.
  Evidence: `tests/unit/test_compare_benchmark.py` has a changed decision, a slow XGBoost, another processor and the committed
  file left alone. On 2026-12-29 the older result with 2 CPUs, from this same machine, agreed with ours, and its CPU limit
  and commit were shown. The limits are in [the API page](../prediction-api.md#benchmark-of-the-model). No other machine
  has run it yet, which is part of task 8.
- [ ] **6. Presentation.** `README.md`, `docs/`. The README takes a reader to the journey, the results, their limits and the
  decisions. It says in the first lines that the data and the costs are simulated.
  Check: a test compares the numbers of the README with their files, as one already does for the model card. A person who
  does not know the project says in their own words, after five minutes, what it does and what it does not prove.
- [x] **7. Clean clone in CI.** `.github/workflows/journey.yml`, `tools/journey.py`, `tools/made_up_dataset.py`.
  A job started by hand or on a schedule follows the journey on Linux with a small model and made-up rows, so that the page
  does not get old. It does not download the dataset or train the real model.
  Check: it runs the commands of the page and not a copy of them. Breaking one command in a branch makes it fail.
  Evidence: on 2026-12-29 the whole page [passed](https://github.com/jaianmenezes03/production-ml-platform/actions/runs/52555133533)
  in a branch, with 983 histories, one champion, one candidate blocked by three gates and the three answers of the table. With
  `poe split` renamed it [stopped there](https://github.com/jaianmenezes03/production-ml-platform/actions/runs/52555131895).
  It reads the commands of the page and of `docs/inspecting-experiments.md`. The download, the benchmark and the comparison
  of the training only show their help. `tests/unit/test_follow_journey.py` fails if the page loses a command with a rule.
- [ ] **8. Independent run.** `docs/`. The engineer follows the journey on their own machine, without help. A record has the
  machine, the commit, the time of each step, every question and every problem.
  Check: the four parts were done. Any help is written down, and a step that needed it is corrected and done again by them
  or by another person. The record has no name or personal data without their permission.
  Found by task 1: the benchmark of the model refused a machine with other programs open, after 25 minutes. The engineer has
  to know it before starting, and this step was never finished in a new clone.
- [ ] **9. Decision and closing.** `docs/`, `README.md`. ADR-008 gets the result as its evidence, or is changed by it. The
  roadmap points to the record.
  Check: every problem of task 8 is corrected or is in the limitations. The commands that changed after the independent
  run were executed again from a clean clone.

## Order

1. Task 1. What it finds can change the tasks after it.
2. Tasks 2, 3 and 5, which share no code. Runs that train or measure use the machine one at a time.
3. Tasks 4 and 6, then 7.
4. Task 8, then 9.

Tasks 1 to 6 do not depend on Phase 7 and could start when Phase 5 closes, if the owner wants to find the problems
earlier. Tasks 8 and 9 come after Phases 4 to 7, because the engineer runs the finished platform.
Tasks 5 and 7 change the tools or a workflow, so they wait for the owner to add `gate-change`.

## Decisions for the owner

1. **Who is independent.** Proposed: an engineer who never worked on this repository and does not get help from who did. The
   owner has to find this person, and it is the only step that cannot be prepared here. A run by the owner in a new clone
   is task 1, and does not close the phase
2. **License.** The repository is public and has no license, so by default others have no clear permission to use or
   change the code. Proposed: the owner chooses one before task 8. The dataset has its own, in [data](../../data/README.md)
3. **Which benchmark.** Proposed: the one of the model, which needs only Docker and the package. The load test of the cluster
   depends much more on the machine, and stays as an extra
4. **Which machines.** Proposed: promise Windows and Linux on x86, which are the ones that CI runs, and say that macOS and
   ARM were never tried. Promising them needs a machine to test on
5. **Our model.** Proposed: do not publish it, and let each engineer train their own. Publishing the package would save
   the training, but [ADR-014](../adr/014-online-serving.md) keeps the image on this machine and that would have to change

## Risks

- **The dataset can disappear.** The endpoint of Kaggle works without login today and could change. The checksums are pinned,
  so a file from another place can be verified, but the journey would need a new address
- **The training may not be equal on another machine.** The official run in a new clone gave the same metrics as
  the earlier ones, but no record shows it on a second machine. Task 2 compares with a tolerance, and does not promise the same bytes
- **The first promotion is easier.** Without a champion there is nothing to be compared with, so only the origin,
  integrity and usefulness gates judge it. The page has to show a blocked candidate too
- **Memory and disk.** The stack, the cluster and MLflow together were never measured on a smaller machine. Task 1 records what
  they use, and the page gives the minimum
- **One person is one opinion.** One successful run shows that it is possible, and not that it is easy for everyone

## What was checked for this plan

On 2026-12-28, by reading the code and the documents. Nothing was run:

- The setup in the README ends at the splits. Training, promotion, package, API and cluster are in `CONTRIBUTING.md` and in
  `docs/prediction-api.md`, and no page has all of them in order
- `load_histories` is called only by `streaming/parity.py` and by tests, so there is no command that only loads histories
- `tools/benchmark_model.py` always writes to `benchmarks/model.json`, over our result. With `--draft` it writes nothing. No
  command compares two results
- An official run and a promotion need a clean `main` equal to `origin/main`. A new clone has it, and so has a fork
- CI runs the checks on Ubuntu and Windows, and the stack and the cluster only on Ubuntu
- GitHub shows no license for the repository, and there is no license file in it

Not checked: how long the whole journey takes, and how much disk it needs. Task 1 starts with them.

## Not in this phase

- Bank Account Fraud Suite, Databricks and AWS profiles. The roadmap has them for later
- The page of the portfolio in the console, which is F7 there
- A public address of the service, a hosted demonstration or a published image
- New features, models or benchmarks. This phase shows what the others delivered
