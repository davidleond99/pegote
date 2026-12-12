#!/usr/bin/env bash
# Publica un entorno con Nginx y un certificado de Let's Encrypt. Se puede repetir.
# Uso (en el servidor, como root): /srv/pegote/<entorno>/app/scripts/server_nginx.sh <entorno> <dominio> <correo>
# El dominio tiene que apuntar ya al servidor (en Cloudflare, con SSL en «Full (strict)»).
set -euo pipefail

main() {
  local domain="${2:?Uso: server_nginx.sh <entorno> <dominio> <correo>}"
  local email="${3:?Uso: server_nginx.sh <entorno> <dominio> <correo>}"
  # shellcheck source=scripts/server_env.sh
  source "$(dirname "$0")/server_env.sh" "${1:-}"

  export DEBIAN_FRONTEND=noninteractive
  dpkg -s nginx certbot >/dev/null 2>&1 || apt-get install -y -q nginx certbot >/dev/null
  install -d /var/www/letsencrypt
  rm -f /etc/nginx/sites-enabled/default
  cloudflare_realip

  local site="/etc/nginx/sites-available/pegote-$PEGOTE_ENV.conf"
  if [ ! -f "/etc/letsencrypt/live/$domain/fullchain.pem" ]; then
    # Primero solo el puerto 80, para que Let's Encrypt pueda validar el dominio.
    cat >"$site" <<EOF
server {
  listen 80;
  listen [::]:80;
  server_name $domain;
  location /.well-known/acme-challenge/ { root /var/www/letsencrypt; }
  location / { return 503; }
}
EOF
    ln -sf "$site" "/etc/nginx/sites-enabled/"
    nginx -t -q && systemctl reload nginx
    certbot certonly --webroot -w /var/www/letsencrypt -d "$domain" \
      --email "$email" --agree-tos --non-interactive --quiet
  fi

  sed -e "s/__DOMAIN__/$domain/g" -e "s/__HTTP_PORT__/$HTTP_PORT/g" -e "s/__WS_PORT__/$WS_PORT/g" \
    "$APP/deploy/nginx/pegote.conf" >"$site"
  ln -sf "$site" "/etc/nginx/sites-enabled/"

  # La renovación automática (timer de certbot) recarga Nginx al cambiar el certificado.
  install -d /etc/letsencrypt/renewal-hooks/deploy
  printf '#!/bin/sh\nsystemctl reload nginx\n' >/etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh
  chmod 755 /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh

  nginx -t -q && systemctl reload nginx
  echo "✅ https://$domain → 127.0.0.1:$HTTP_PORT"
}

# IP real del cliente detrás de Cloudflare (rangos publicados por Cloudflare).
cloudflare_realip() {
  local conf=/etc/nginx/conf.d/cloudflare-realip.conf ips
  ips="$(curl -fsS https://www.cloudflare.com/ips-v4; echo; curl -fsS https://www.cloudflare.com/ips-v6)"
  {
    echo "# Generado por scripts/server_nginx.sh"
    grep -E '^[0-9a-f:.]+/[0-9]+$' <<<"$ips" | sed 's/.*/set_real_ip_from &;/'
    echo "real_ip_header CF-Connecting-IP;"
  } >"$conf"
}

main "$@"
exit
