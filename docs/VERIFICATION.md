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

State what was not verified. Do not replace a missing check with an assumption.
