# MLflow is down

The server that has the runs and the champion stopped. The commands are for the server of this machine, on port 5000.

## Symptom

A promotion, `registry.pack` or `poe release` ends with 1. It says `No MLflow server answered`, or `MLflow stopped answering in
the middle` if the command had already begun. Whoever asks for predictions notices nothing.

## How to confirm

- `uv run python -m fraud_platform.registry.champion` says `No MLflow server answered` and the address. If the address is not the one
  of your server, correct `MLFLOW_TRACKING_URI`. If it shows the champion, MLflow is already back
- Ask for a prediction. It answers 200. If it does not, there is another incident too

## Effect on the answers

None. The model and its thresholds are in the image of the service, which never asks MLflow for anything.

What stops is training, promotion and a new release. A release reads MLflow before it changes the cluster, so
the version that is running stays. A promotion only changes the champion in its last step.

## Steps

1. Read the last lines of the terminal of the server, which say why it stopped. If the disk is full, solve that first
2. Make sure that no old server is left. On Windows two of them can share the port, and then commands hang
3. `uv run mlflow server --host 127.0.0.1 --port 5000 --workers 1` starts it again. Run it from the same folder as before, which has
   `mlflow.db` and `mlartifacts`, and leave it running

## How to know that it ended

- `uv run python -m fraud_platform.registry.champion` shows the same version and digest as before. If a promotion was running, it can
  also show the new one, and then the promotion is done
- Repeat the command that failed. A training that was interrupted starts again from the beginning

## What never to do

- Start the server in another folder. It makes an empty store there, and says that there is no champion yet
- Delete `mlflow.db` or `mlartifacts`. The champion, its runs and its approval are only there
- Move the alias of the champion by hand, or use `poe cluster-deploy` to release without MLflow. Both skip the checks, and
  the service does not need a new version to go on
