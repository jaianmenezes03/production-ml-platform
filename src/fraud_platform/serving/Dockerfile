# The service with one model. Built from the root of the repository, see docs/prediction-api.md.
FROM ghcr.io/astral-sh/uv:0.9.26@sha256:9a23023be68b2ed09750ae636228e903a54a05ea56ed03a934d00fe9fbeded4b AS uv

FROM python:3.12-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
WORKDIR /app
COPY pyproject.toml uv.lock ./
# The disk is read-only when it runs, so everything is compiled here.
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    uv sync --locked --no-default-groups --no-install-project --no-cache --no-python-downloads --compile-bytecode
COPY src/fraud_platform fraud_platform
RUN python -m compileall -q fraud_platform
ENV PATH=/app/.venv/bin:$PATH PYTHONPATH=/app PYTHONUNBUFFERED=1

# The folder written by registry.pack is not in the repository, so it is a build context of its own.
COPY --from=package --chmod=555 . /package
ARG MODEL_DIGEST
ENV FRAUD_API_PACKAGE=/package FRAUD_API_DIGEST=$MODEL_DIGEST FRAUD_API_HOST=0.0.0.0
# A number, because Kubernetes cannot tell if a name is root.
USER 65534:65534
# Another model, or files that changed, stop the build here.
RUN ["python", "-c", "import os; from pathlib import Path; from fraud_platform.registry.package import read_package; read_package(Path('/package'), os.environ['FRAUD_API_DIGEST'])"]
CMD ["python", "-m", "fraud_platform.serving"]
