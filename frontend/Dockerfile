FROM nginx:1.27-alpine

ENV PAINT_UPSTREAM=paint-service:8000 \
    PALETTE_UPSTREAM=palette-service:8000 \
    NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1

COPY default.conf.template /etc/nginx/templates/default.conf.template
COPY index.html styles.css app.js /usr/share/nginx/html/
EXPOSE 8080
