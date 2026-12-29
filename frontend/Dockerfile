# The built console and the proxy to the prediction API, see frontend/README.md. Built from this folder.
FROM node:24.13.0-trixie-slim@sha256:036dfa7e82a1e867b09248440a2b6635b3f8de557f69e60bac923a10c6e696a8 AS build
WORKDIR /console
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
# Corepack reads the version of pnpm from package.json.
RUN corepack enable && COREPACK_ENABLE_DOWNLOAD_PROMPT=0 pnpm install --frozen-lockfile
COPY index.html vite.config.ts tsconfig.json tsconfig.base.json tsconfig.app.json tsconfig.node.json ./
COPY public public
COPY src src
RUN pnpm build

FROM caddy:2.11.9@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7 AS server
# A plain copy loses the permission to open ports below 1024. With it, the file does not run without capabilities.
RUN cp /usr/bin/caddy /caddy

FROM scratch
COPY --from=server /caddy /caddy
COPY Caddyfile /Caddyfile
COPY --from=build /console/dist /console
# A number, because Kubernetes cannot tell if a name is root.
USER 65534:65534
CMD ["/caddy", "run", "--config", "/Caddyfile", "--adapter", "caddyfile"]
