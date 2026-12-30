ARG NODE_IMAGE=node:22-alpine
ARG CADDY_IMAGE=caddy:2-alpine
FROM ${NODE_IMAGE} AS source
WORKDIR /app
COPY package*.json ./
RUN --mount=type=cache,target=/root/.npm npm ci
COPY . .

FROM source AS build
# Vite embeds these public browser settings into JavaScript at build time.
ARG VITE_API_URL
ARG VITE_SUPABASE_URL
ARG SUPABASE_PUBLISHABLE
ARG VITE_RELEASE_MODE
RUN if [ -n "$VITE_RELEASE_MODE" ]; then \
    node -e 'const e=process.env; if (!/^https:\/\/[a-z0-9-]+\.supabase\.co$/.test(e.VITE_SUPABASE_URL) || !/^sb_publishable_[a-zA-Z0-9_-]+$/.test(e.SUPABASE_PUBLISHABLE) || !["demo","full"].includes(e.VITE_RELEASE_MODE) || e.VITE_API_URL) process.exit(1)'; fi
RUN test -n "$VITE_SUPABASE_URL" && \
    test -n "$SUPABASE_PUBLISHABLE" && \
    VITE_SUPABASE_PUBLISHABLE_KEY="$SUPABASE_PUBLISHABLE" npm run build

# Static files only. Private API routing and TLS require a separate Caddyfile.
FROM ${CADDY_IMAGE} AS static
COPY --from=build /app/dist/ /srv/
CMD ["caddy", "file-server", "--root", "/srv", "--listen", ":8080"]

# Compose continues to use Vite and live source mounts by default.
FROM source AS development
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
