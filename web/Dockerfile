# syntax=docker/dockerfile:1.7
# HotelFlow web image: the Vite build served by nginx. For the hosting session after submission;
# the 17 Dec demo runs from scripts/demo.sh. Build from the repo root:
#
#   docker build -f web/Dockerfile -t hotelflow-web .
#   docker run -p 8080:8080 -e API_URL=http://api:8000 hotelflow-web
#   (Azure: -e API_URL=http://ca-hotelflow-api -e API_HOST=ca-hotelflow-api -e REAL_IP_FROM_XFF=on)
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
ENV API_URL=http://api:8000 \
    API_HOST= \
    REAL_IP_FROM_XFF=off
COPY <<'NGINX' /etc/nginx/templates/default.conf.template
# nginx site for the web image (web/Dockerfile). ${API_URL} is filled in at container start
# by the nginx image's envsubst step; nginx's own $variables are left alone.

# Only a WebSocket sends "Connection: upgrade". Other requests send no Connection header: with
# "close", the proxy in front of the API (Azure) may drop the connection before a long answer
# has been read to the end.
map $http_upgrade $connection_upgrade {
    default upgrade;
    ''      '';
}

# Host header for the API. Empty API_HOST = keep the browser's host (Docker Compose). Azure
# Container Apps route internal traffic by Host, so there API_HOST is the API app's name
# (docs/deployment.md §2); the public host still reaches the API as X-Forwarded-Host.
map "${API_HOST}" $api_host {
    ""      $host;
    default "${API_HOST}";
}

# The guest's IP for the API's rate limits (SEC-07), sent as X-HotelFlow-Client-IP (any value
# the browser sent is replaced). REAL_IP_FROM_XFF=on (Azure: the platform's front proxy is the
# only way in and appends the real peer) takes the last X-Forwarded-For entry; off (default)
# takes the TCP peer, since a client could write X-Forwarded-For itself.
map "${REAL_IP_FROM_XFF}|$http_x_forwarded_for" $client_ip {
    "~^on\|(?:.*,)?\s*(?<last>[^,\s]+)\s*$" $last;
    default $remote_addr;
}

# Keep https when a front proxy terminated TLS (Azure), else the scheme nginx saw.
map $http_x_forwarded_proto $forwarded_proto {
    ""      $scheme;
    default $http_x_forwarded_proto;
}

server {
    listen 8080;
    server_name _;
    root /usr/share/nginx/html;

    # Text is sent compressed (the API compresses its own JSON; this covers the built app).
    gzip on;
    gzip_comp_level 5;
    gzip_min_length 1024;
    gzip_vary on;
    gzip_types text/css application/javascript text/javascript application/json image/svg+xml;

    # A whole API answer fits in memory (1 MB), so a long list never depends on a temp file: on
    # Azure, the full bookings list (150 KB) was cut off half way (ERR_HTTP2_PROTOCOL_ERROR).
    proxy_buffer_size 16k;
    proxy_buffers 16 64k;
    proxy_busy_buffers_size 128k;
    proxy_max_temp_file_size 0;

    # PDF uploads are capped at 10 MB by the API (SPEC §7.1); leave a little room for the form.
    client_max_body_size 12m;

    location /api/ {
        proxy_pass ${API_URL};
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;          # WebSocket /api/<slug>/live
        proxy_set_header Connection $connection_upgrade;
        proxy_set_header Host $api_host;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $forwarded_proto;
        proxy_set_header X-HotelFlow-Client-IP $client_ip;
        # A guest turn can take a while, and on Azure the first request after idle waits for
        # the API to start (cold start, docs/deployment.md §7).
        proxy_read_timeout 180s;
    }

    location /media/ {
        proxy_pass ${API_URL};
        proxy_set_header Host $api_host;
        proxy_set_header X-Forwarded-Host $host;
        proxy_read_timeout 180s;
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
