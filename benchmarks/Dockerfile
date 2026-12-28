# The image of the service and ONNX Runtime, only to compare them. Built by tools/benchmark_model.py.
ARG SERVING
FROM ghcr.io/astral-sh/uv:0.9.26@sha256:9a23023be68b2ed09750ae636228e903a54a05ea56ed03a934d00fe9fbeded4b AS uv

FROM ${SERVING}
USER 0:0
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    uv sync --locked --no-default-groups --group benchmark --no-install-project --no-cache --no-python-downloads --compile-bytecode
USER 65534:65534
