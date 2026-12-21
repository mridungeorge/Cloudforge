# CloudForge web app as a container (deploy/gcp). Build from apps/web:
#   docker build -t cloudforge-web apps/web
# The /api/* rewrite is fixed at build time, so the API's address inside the deployment is passed
# as a build argument. Vercel does not use this file.
FROM node:24-bookworm-slim AS build
WORKDIR /web
RUN corepack enable
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
ARG CLOUDFORGE_API_URL=http://api:8000
ENV CLOUDFORGE_API_URL=$CLOUDFORGE_API_URL CLOUDFORGE_STANDALONE=1 NEXT_TELEMETRY_DISABLED=1
RUN pnpm run build

FROM node:24-bookworm-slim
WORKDIR /web
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
COPY --from=build --chown=node:node /web/.next/standalone ./
COPY --from=build --chown=node:node /web/.next/static ./.next/static
USER node
EXPOSE 3000
CMD ["node", "server.js"]
