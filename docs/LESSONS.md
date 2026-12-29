# Lessons

General rules learned from mistakes in this repo. Write the principle, not the story.
Each entry has the rule and how to check it.

- **Profile a dataset before designing around it.** Confirm that it has the entities, time span and
  positive cases the planned features need, and look for values that reveal the label by construction.
- **Run the real integration and read its logs.** Mocks hide what libraries log on their own, such as
  signed URLs and tokens.
- **Judge a change with the trusted version of the check.** A gate that runs from the proposed branch
  can be loosened by the same branch. Confirm by weakening the gate and its checker together.
- **Isolate tests from the environment that launches them.** Git hooks export `GIT_*` variables, so a
  test that runs git can touch the real repo. Run the suite once from inside a hook.
- **Never call git in a fixture shared by a file or a module.** It runs before the protection in `tests/unit/conftest.py`,
  which works test by test, so the `GIT_*` variables of a hook still point at the real repo. Call git only in a fixture
  of a single test, and look at every `scope="module"` in review.
- **Break the code to test the test.** A check can pass because it covers less than its name says. Confirm with
  `tools/check_test_strength.py`, and never compute the expected value with the code under test.
- **Refuse bad input everywhere, not where someone remembered.** Comparisons with NaN are false and pass in
  silence. `tests/unit/test_input_contracts.py` requires a case for every public evaluation function.
- **Ids can reveal the label.** Numbers in order of appearance pointed to the fraud. Measure how a new column
  relates to the label before using it.
- **Choose training rows with training labels only.** Validation labels may decide which rows are reported, never what
  a model learns from. Checked by `tests/unit/test_artifacts.py`.
- **A timeout is not a failed test.** `tools/check_test_strength.py` counts a run over its limit as a change that was
  noticed. Set `OMP_NUM_THREADS=1` and leave the machine free, or the result says nothing.
- **A process that fails also has to end.** A client can refuse the work and then hang while it closes. Run the failure
  in a process of its own, with a time limit, and check its exit code.
- **Check that a service is healthy by using it.** Its own health address can answer well while what it depends on is
  down. Stop each dependency once and confirm that the check fails.
- **The first end of a partition may not be the end.** Right after a commit, a reader of committed events can be told that
  a partition ended before its last events. Read until the offset where it really ends, as `tests/stack/committed.py` does.
- **Assume that a library keeps state for the whole process.** Two threads can see each other's half-made changes, such as
  the filters of `warnings`, and it shows only now and then. Repeat with `sys.setswitchinterval(1e-6)` before calling a
  failure random.
- **Never replace the reason of a failure with less information.** What is read later can be empty, or a notice that the log
  is gone, and it can come without an error. Keep the first reason until another real one arrives, and test it with both.
- **A test that is not selected is still imported.** Never open a client, a connection or a thread at the top of a test
  file. A Kafka client without a broker wrote its errors into the SQLite file of another test on Windows, now and then.
  Checked by `tests/unit/test_collection.py`.
- **Repeat a rare failure with the exact command of the job.** Fewer folders or another temporary folder can leave the
  cause out. Keep the broken file, because its content can name the culprit.
