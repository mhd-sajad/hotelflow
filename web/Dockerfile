# syntax=docker/dockerfile:1.7
# HotelFlow web image: the Vite build served by nginx. For the hosting session after submission;
# the 17 Dec demo runs from scripts/demo.sh. Build from the repo root:
#
#   docker build -f web/Dockerfile -t hotelflow-web .
#   docker run -p 8080:8080 -e API_URL=http://api:8000 hotelflow-web
#
# The app calls the API on its own origin (/api, /media, WebSocket /api/<slug>/live), so the
# API address is not compiled in: nginx proxies those paths to API_URL, set at run time
# (nginx's envsubst templates).

# ---------------------------------------------------------------- build
FROM node:22-bookworm-slim AS build
ENV PNPM_HOME=/pnpm PATH=/pnpm:$PATH
RUN corepack enable
WORKDIR /web
COPY web/package.json web/pnpm-lock.yaml ./
RUN --mount=type=cache,target=/pnpm/store \
    pnpm install --frozen-lockfile
COPY web/ ./
ENV VITE_API_MODE=http
RUN pnpm build

# ---------------------------------------------------------------- runtime (non-root nginx on :8080)
FROM nginxinc/nginx-unprivileged:1.29-alpine AS runtime
ENV API_URL=http://api:8000
COPY <<'NGINX' /etc/nginx/templates/default.conf.template
# nginx site for the web image (web/Dockerfile). ${API_URL} is filled in at container start
# by the nginx image's envsubst step; nginx's own $variables are left alone.

map $http_upgrade $connection_upgrade {
    default upgrade;
    ''      close;
}

server {
    listen 8080;
    server_name _;
    root /usr/share/nginx/html;

    # PDF uploads are capped at 10 MB by the API (SPEC §7.1); leave a little room for the form.
    client_max_body_size 12m;

    location /api/ {
        proxy_pass ${API_URL};
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;          # WebSocket /api/<slug>/live
        proxy_set_header Connection $connection_upgrade;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;                         # a guest turn can take a while
    }

    location /media/ {
        proxy_pass ${API_URL};
        proxy_set_header Host $host;
    }

    # Hashed build assets can be cached for a long time.
    location /assets/ {
        try_files $uri =404;
        add_header Cache-Control "public, max-age=31536000, immutable";
    }

    # Single-page app: every other path is a client-side route.
    location / {
        try_files $uri /index.html;
        add_header Cache-Control "no-cache";
    }
}
NGINX
COPY --from=build /web/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1:8080/ || exit 1
