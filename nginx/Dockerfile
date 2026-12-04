# Nginx Dockerfile for reverse proxy
# The base is pinned by digest (nginx 1.30.8, stable-alpine, multi-arch index). In production a CONFIG change is
# applied with `nginx -s reload` (zero downtime), but a different nginx BINARY needs the container recreated
# (a 2-5 s blip), which deploy.sh only does with --allow-nginx-restart. Pinning keeps that a deliberate act:
# bump this line (e.g. for a security release) and deploy once with allow_nginx_restart=true in a quiet hour.
FROM nginx:stable-alpine@sha256:8eb04fe3b385090e9aa02961f77398ad09b6bf33ab07f6669a5bb7acce22c0d3

# Replace default process config (workers, timeouts) and site config.
# Drop 10-listen-on-ipv6-by-default.sh: with a custom conf.d file it still runs
# `apk manifest nginx` and can hang for minutes, so nginx never binds 80/443.
# IPv6 listen directives live in nginx.conf instead.
RUN rm /etc/nginx/conf.d/default.conf \
    && rm -f /docker-entrypoint.d/10-listen-on-ipv6-by-default.sh \
    && rm -f /docker-entrypoint.d/30-tune-worker-processes.sh
RUN apk add --no-cache openssl
COPY nginx.conf.main /etc/nginx/nginx.conf
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY https-app.conf /etc/nginx/snippets/https-app.conf
# Default upstream (dev). Production bind-mounts /etc/nginx/active from the host to switch releases.
COPY active/upstream.conf /etc/nginx/active/upstream.conf
COPY localhost-cert.cnf /etc/nginx/localhost-cert.cnf
COPY docker-entrypoint.d/20-localhost-cert.sh /docker-entrypoint.d/20-localhost-cert.sh
RUN chmod +x /docker-entrypoint.d/20-localhost-cert.sh

# Create SSL certificate directory (certificates will be mounted at runtime)
RUN mkdir -p /etc/ssl/landarsfood

# Create log directories
RUN mkdir -p /var/log/nginx

# Expose ports
EXPOSE 80 443

# Health check: HTTP 200 from nginx itself (must not 301 to HTTPS or proxy Django).
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD wget -q --tries=1 -O /dev/null --header=Host:localhost http://127.0.0.1/nginx-health || exit 1

# Start nginx
CMD ["nginx", "-g", "daemon off;"]
