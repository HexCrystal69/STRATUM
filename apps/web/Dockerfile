# STRATUM Web Console — Multi-stage build served by unprivileged nginx with same-origin proxy
FROM node:22-alpine AS build

WORKDIR /app
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY apps/web/ ./
RUN npm run build

FROM nginx/nginx-unprivileged:alpine AS runtime

USER 0
RUN apk upgrade --no-cache busybox busybox-binsh ssl_client
COPY apps/web/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

USER 101
EXPOSE 8080

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD ["wget", "-qO-", "http://127.0.0.1:8080/health/live"]
