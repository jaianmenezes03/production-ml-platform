# The release check, see tools/release_check.py. Built from the root of the repository.
FROM ghcr.io/astral-sh/uv:0.9.26@sha256:9a23023be68b2ed09750ae636228e903a54a05ea56ed03a934d00fe9fbeded4b AS uv

FROM python:3.12-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    uv sync --locked --only-group release-check --no-cache --no-python-downloads --compile-bytecode
COPY src/fraud_platform fraud_platform
COPY tools/release_check.py tools/check_pods.py ./
RUN python -m compileall -q fraud_platform release_check.py check_pods.py
ENV PATH=/app/.venv/bin:$PATH PYTHONPATH=/app PYTHONUNBUFFERED=1
# A number, because Kubernetes cannot tell if a name is root.
USER 65534:65534
ENTRYPOINT ["python", "/app/release_check.py"]
