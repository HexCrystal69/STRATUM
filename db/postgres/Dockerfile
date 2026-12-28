# STRATUM Hardened PostgreSQL 16 Image (Alpine-based, pinned base digest, flattened)
# 1. Upgrades Alpine busybox/busybox-binsh/ssl_client to patched 1.38.0-r13+.
# 2. Replaces Go 1.24.6 gosu binary with Alpine's minimal pure-C su-exec (0.3-r0) via symlink,
#    preserving docker-entrypoint.sh line 348 exec privilege-drop & PID 1 signal handling.
# 3. Flattens via multi-stage FROM scratch so deleted Go gosu bytes do not linger in lower layers.
FROM postgres:16-alpine@sha256:e7642ac3e515e24afb33f63eb6a21f3326e4c0ae6110129f5ef206ee48502c93 AS base

RUN apk upgrade --no-cache busybox busybox-binsh ssl_client && \
    apk add --no-cache su-exec && \
    rm -f /usr/local/bin/gosu && \
    ln -s /sbin/su-exec /usr/local/bin/gosu

FROM scratch
COPY --from=base / /

ENV PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
    LANG="en_US.utf8" \
    PG_MAJOR="16" \
    PG_VERSION="16.16" \
    PGDATA="/var/lib/postgresql/data"

VOLUME /var/lib/postgresql/data
EXPOSE 5432
STOPSIGNAL SIGINT
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["postgres"]
