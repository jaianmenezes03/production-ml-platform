# Verification

A change is done when its proof was produced on the current version of the code.
`uv run poe check` is always required and never sufficient on its own.

- **Bug fix**: a test that failed before the change and passes after it
- **Data or features**: row counts before and after, plus the leakage checks
- **Training or evaluation**: a full run, with metrics and confidence intervals from its output
- **Promotion gate**: one candidate that passes and one that is blocked
- **API**: real requests against the running service, valid and invalid
- **Container or Kubernetes**: the workload running and answering its health checks
- **Performance**: before and after numbers with hardware, load and duration
- **Documentation**: every command in it executed as written

To confirm that the tests protect a change, run `uv run python tools/check_test_strength.py`. It breaks the
changed lines in a copy and lists what no test noticed. Each one needs a test or an explanation.
Set `PYTEST_ADDOPTS="-m 'not stack'"` when a test of the stack names the changed module, because the copy has no
`compose.yaml`.

State what was not verified. Do not replace a missing check with an assumption.

## Review

Read the full diff before opening a pull request. Changes to features, evaluation, gates, the API
contract, security or architecture also need a review by someone who did not write them.

## Machine learning checks

Each check arrives together with the feature it protects.

- **Schema validation**, Phase 1: one broken example per rule is rejected
- **Temporal leakage**, Phase 1: removing future events does not change any feature value
- **Training-serving skew**, Phases 3 and 4: the same transaction gets the same features and score
  offline and online
- **Delayed labels**, Phase 6: a label is invisible before its confirmation time
