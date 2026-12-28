# Prediction API

Scores one transaction with the history of its card. The design is in [ADR-014](adr/014-online-serving.md), and the
requests, answers and errors are in [openapi.json](../src/fraud_platform/serving/openapi.json).

## Run it

It needs the stack and a package of the champion, written by `fraud_platform.registry.pack`
([contributing](../CONTRIBUTING.md)). Then set three variables:

- `FRAUD_API_PACKAGE`, the folder of the package
- `FRAUD_API_DIGEST`, the digest of its model
- `FRAUD_API_KEYS`, a JSON object with the name and the key of each caller, such as `{"console": "<key>"}`. A key has 32
  characters or more. Never commit one

`uv run python -m fraud_platform.serving` starts it on `127.0.0.1:8000`. The other settings and their limits are in
`src/fraud_platform/serving/settings.py`, each with the prefix `FRAUD_API_`. A name that does not exist is refused.

- `POST /v1/predictions` needs the key in the header `X-API-Key`
- `GET /healthz` says that the process answers
- `GET /readyz` says that the model is loaded, warm and gives the expected score

## Image

The image has one model, only the packages that serving needs, and a user that is not root. From the root of the
repository, with the folder of the package and its digest:

`docker build -f src/fraud_platform/serving/Dockerfile --build-context package=<folder> --build-arg MODEL_DIGEST=<digest> -t fraud-platform/serving:local .`

The build fails if the package has another model. With `FRAUD_API_KEYS` set in the shell and the stack running:

`docker run --rm --read-only --cap-drop ALL --security-opt no-new-privileges --stop-timeout 15 --network fraud-platform_default -p 127.0.0.1:8000:8000 -e FRAUD_API_STORE=http://feast:6566 -e FRAUD_API_KEYS fraud-platform/serving:local`

Keep the stop timeout above `FRAUD_API_DRAIN_SECONDS` plus 6. Some versions of Docker wait only one second, and then the
requests that were accepted are lost. Never push the image outside this machine, because the model is in it.

## Good to know

- Asking for a prediction does not add the transaction to the history. Only the updater does
- The time has no time zone, as in the training data
- A stop first turns `/readyz` off, and goes on answering for `FRAUD_API_DRAIN_SECONDS`
- The time limit starts when the headers of a request end. The server does not limit how long they take
- A request that is not valid HTTP gets a plain 400 from the server, before the API and its error format
- The logs are one JSON object in each line, with the request id and never a value of the request

After changing the contract, `uv run python -m fraud_platform.serving.openapi` updates `openapi.json`.
