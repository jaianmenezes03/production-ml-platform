# A pod was killed

The process of a pod ended without a warning, for example because it had no memory left. The commands are for the cluster of
[the API](../prediction-api.md#cluster).

## Symptom

For a short time some calls lose their connection or get no answer. The others go on normally, because another pod answers
them.

## How to confirm

- `docker exec fraud-platform-control-plane kubectl --namespace fraud describe pods --selector app=fraud-api` shows `Last State: Terminated` with `Exit Code: 137` in one pod. The
  reason says `OOMKilled` if the memory ended. With another exit code the process failed by itself, and this is not the
  right runbook

## Effect on the answers

The calls that this pod was answering are lost, and so are the new ones that it gets until Kubernetes notices. No answer is
wrong. Asking for a prediction changes nothing, so the caller can send the same one again.

## Steps

1. `docker exec fraud-platform-control-plane kubectl --namespace fraud rollout status deployment/fraud-api --timeout 120s` waits until every pod is ready. Kubernetes starts the
   killed one again by itself
2. If the reason is `OOMKilled`, or the restarts go on growing, more memory in `resources` of the chart only gains time.
   Find out what changed, and if it was the version, follow [the wrong version](wrong-version.md)

## How to know that it ended

- `docker exec fraud-platform-control-plane kubectl --namespace fraud get pods --selector app=fraud-api` shows every pod ready, and the restarts stopped growing
- Ask for predictions for a minute. None loses its connection

## What never to do

- Delete the other pods to start clean. They are the ones that answer
- Turn off the limit of memory. One pod could then take the memory of everything else on the machine
