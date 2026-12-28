FROM ghcr.io/astral-sh/uv:0.9.26@sha256:9a23023be68b2ed09750ae636228e903a54a05ea56ed03a934d00fe9fbeded4b AS uv

FROM python:3.12-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /feature_store
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-cache --no-python-downloads
# gunicorn writes a socket under the home folder, and only /tmp can be written.
ENV PATH=/feature_store/.venv/bin:$PATH PYTHONUNBUFFERED=1 HOME=/tmp
COPY feature_store.yaml definitions.py healthcheck.py ./
# The registry is part of the image, so the server always matches the definitions beside it.
RUN feast apply
USER nobody
# By default the only worker restarts after about 1,000 requests, and the ones that arrive then fail.
CMD ["feast", "serve", "--host", "0.0.0.0", "--no-access-log", "--max-requests", "0", "--max-requests-jitter", "0"]
