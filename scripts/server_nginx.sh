#!/usr/bin/env bash
# Publica un entorno con Nginx y un certificado de Let's Encrypt. Se puede repetir.
# Uso (en el servidor, como root): /srv/pegote/<entorno>/app/scripts/server_nginx.sh <entorno> <dominio> <correo>
# El dominio tiene que apuntar ya al servidor a través del proxy de Cloudflare (nube naranja),
# con SSL en «Full (strict)».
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

  local cf_ips
  cf_ips="$(cloudflare_ips)"
  cloudflare_realip "$cf_ips"
  security_conf
  cloudflare_firewall "$cf_ips"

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
    nginx -t -q
    systemctl reload nginx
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

  nginx -t -q
  systemctl reload nginx
  echo "✅ https://$domain → 127.0.0.1:$HTTP_PORT"
}

# Rangos de IP publicados por Cloudflare, uno por línea.
cloudflare_ips() {
  local ips
  ips="$(curl -fsS https://www.cloudflare.com/ips-v4; echo; curl -fsS https://www.cloudflare.com/ips-v6)"
  grep -E '^[0-9a-f:.]+/[0-9]+$' <<<"$ips" || { echo "❌ No se pudieron leer las IP de Cloudflare" >&2; exit 1; }
}

# IP real del cliente detrás de Cloudflare.
cloudflare_realip() {
  {
    echo "# Generado por scripts/server_nginx.sh"
    sed 's/.*/set_real_ip_from &;/' <<<"$1"
    echo "real_ip_header CF-Connecting-IP;"
  } >/etc/nginx/conf.d/cloudflare-realip.conf
}

# Ajustes comunes: sin versión de Nginx, límite de login y servidor por defecto que corta
# lo que no llega con el dominio (escáneres que entran por la IP).
security_conf() {
  cat >/etc/nginx/conf.d/pegote-security.conf <<'EOF'
# Generado por scripts/server_nginx.sh
server_tokens off;
limit_req_zone $binary_remote_addr zone=pegote_login:10m rate=10r/m;
limit_req_status 429;

server {
  listen 80 default_server;
  listen [::]:80 default_server;
  listen 443 ssl default_server;
  listen [::]:443 ssl default_server;
  server_name _;
  ssl_reject_handshake on;
  return 444;
}
EOF
}

# Solo Cloudflare llega a 80/443: nadie entra a la web saltándose su proxy.
# Si en Cloudflare se quita el proxy (nube gris), la web deja de verse: hay que volver a activarlo.
cloudflare_firewall() {
  local ip
  while read -r ip; do
    ufw allow proto tcp from "$ip" to any port 80,443 comment cloudflare >/dev/null
  done <<<"$1"
  ufw delete allow 80/tcp >/dev/null 2>&1 || true
  ufw delete allow 443/tcp >/dev/null 2>&1 || true
}

main "$@"
exit
