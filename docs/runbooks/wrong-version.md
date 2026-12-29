# A wrong version was released

The pods are ready and the answers are not the right ones. `poe release` finds this and goes back by itself. It can still
happen after `poe cluster-deploy`, which does not compare the answers, or if the way back failed. The commands are for the
cluster of [the API](../prediction-api.md#cluster).

## Symptom

Every call answers 200, and the decisions or the `thresholds` in the answers are not the ones of the approved version.
`/healthz` and `/readyz` say that all is well.

## How to confirm

- `docker exec fraud-platform-control-plane kubectl --namespace fraud get deployment fraud-api --output wide` shows the digest of the image that is running. It is not the one that the
  last good `poe release` wrote
- `helm --kubeconfig artifacts/cluster/kubeconfig --namespace fraud history fraud-api` shows when it changed, and the revision before it

## Effect on the answers

They arrive in time and are wrong, so no caller gets an error. Each decision since the release may have to be reviewed.

## Steps

1. `helm --kubeconfig artifacts/cluster/kubeconfig --namespace fraud rollback fraud-api --wait --timeout 180s` goes back to the revision before the last one. If that one is not good
   either, write the number of the right one after `fraud-api`
2. `docker exec fraud-platform-control-plane kubectl --namespace fraud rollout status deployment/fraud-api --timeout 120s` waits until the old pods are gone

## How to know that it ended

- `docker exec fraud-platform-control-plane kubectl --namespace fraud get deployment fraud-api --output wide` shows the digest of the good version
- The [release check](../prediction-api.md#release-check) says `good`, or a prediction with a known answer is right

## What never to do

- Trust `/readyz`. The wrong version passes it
- Release a correction in a hurry. Go back first, and then use `poe release`, which compares the answers
- Uninstall the release. Then nobody answers, and Helm forgets the version to go back to
