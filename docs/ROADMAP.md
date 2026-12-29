# Roadmap

A phase closes only when its exit criteria were demonstrated.

- [x] **Phase 1, data and training.** A clean environment reproduces training on point-in-time
  features. Held-out metrics, business cost and leakage checks are documented.
  See the [plan](plans/phase-1.md).
- [x] **Phase 2, model lifecycle.** A deliberately failing candidate cannot be promoted. The deployed
  artifact version is traceable. CI runs the same gates as `poe check`.
  Nothing is deployed before Phase 4, so the version traced here is the champion of the registry.
  See the [plan](plans/phase-2.md).
- [x] **Phase 3, feature store and streaming.** A chronological replay through Redpanda produces the
  same feature values online and offline.
  See the [plan](plans/phase-3.md).
- [ ] **Phase 4, serving and Kubernetes.** The service rejects invalid requests, survives pod
  replacement and scales under a reproducible load test.
  See the [plan](plans/phase-4.md).
- [ ] **Phase 5, deployment automation.** A new version is deployed and a deliberately unhealthy one
  is rolled back.
  See the [plan](plans/phase-5.md).
- [ ] **Phase 6, monitoring and retraining.** Delayed labels are joined to predictions. Injected drift
  is detected, a candidate is trained and unsafe promotion stays blocked.
  See the [plan](plans/phase-6.md).
- [ ] **Phase 7, cost and reliability.** Cost of false positives, false negatives and each prediction
  is reported from measured runs. Incident exercises have runbooks.
- [ ] **Phase 8, portfolio.** An independent engineer runs the platform, inspects experiments, calls
  inference and reproduces one benchmark.

The operations console follows these phases and shows only what they already deliver. See its
[plan](plans/console.md).

Later: Bank Account Fraud Suite as a second use case, Databricks and AWS profiles.
