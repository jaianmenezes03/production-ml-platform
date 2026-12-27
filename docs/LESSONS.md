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
