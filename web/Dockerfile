# syntax=docker/dockerfile:1
# What: the image of the web app (Next.js standalone server).
# Why: the reference deployment is Docker Compose on one Linux host (docs/DEPLOYMENT.md).
# Build: docker build -t job-copilot-web web

FROM node:24-alpine AS deps
WORKDIR /web
# `npm ci` installs exactly what package-lock.json says and fails if it is out of date.
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund


FROM node:24-alpine AS build
WORKDIR /web
ENV NEXT_TELEMETRY_DISABLED=1
COPY --from=deps /web/node_modules ./node_modules
COPY . .
# No build arguments and no secrets: the API address is read when a request arrives
# (src/server/api-proxy.ts), so the same image runs on every host.
RUN npm run build


FROM node:24-alpine
# Logo.dev publishable key for company logos (README, "Company logos"). Optional: without it
# initials are shown. It is a public key (it is sent in every logo address), so it may sit in
# the image; the server reads it per request, so `environment:` at run time overrides it.
ARG NEXT_PUBLIC_LOGO_DEV_KEY=""
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0 \
    NEXT_PUBLIC_LOGO_DEV_KEY=${NEXT_PUBLIC_LOGO_DEV_KEY}
WORKDIR /web

# The standalone output holds the server and only the node_modules it needs; the static
# assets and public files are copied next to it (Next does not include them).
COPY --from=build --chown=node:node /web/.next/standalone ./
COPY --from=build --chown=node:node /web/.next/static ./.next/static
COPY --from=build --chown=node:node /web/public ./public

USER node
EXPOSE 3000

# /login is public and needs no API call, so this checks the web server alone.
HEALTHCHECK --interval=15s --timeout=4s --start-period=20s --retries=5 \
    CMD ["node", "-e", "fetch('http://127.0.0.1:3000/login').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"]

CMD ["node", "server.js"]
