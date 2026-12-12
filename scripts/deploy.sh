#!/usr/bin/env bash
# Despliega una rama o etiqueta en un entorno del servidor.
# Desde el Mac, después de `git push servidor <rama>`:
#   ssh pegote /srv/pegote/staging/app/scripts/deploy.sh staging develop
# Pasos: copia de la base → código del <ref> → imagen → -u de los módulos → solo módulos de
# Pegote → arranque → comprobación. Producción solo acepta etiquetas ya desplegadas en staging.
# Todo va dentro de main(): bash lo lee entero antes de que el checkout cambie este fichero.
set -euo pipefail

main() {
  local ref="${2:?Uso: deploy.sh <entorno> <rama|etiqueta>}" commit dump
  # shellcheck source=scripts/server_env.sh
  source "$(dirname "$0")/server_env.sh" "${1:-}"
  cd "$APP"

  git fetch -q --prune --tags origin '+refs/heads/*:refs/remotes/origin/*'
  commit="$(git rev-parse -q --verify "origin/$ref^{commit}" || git rev-parse -q --verify "refs/tags/$ref^{commit}")" ||
    fail "No existe la rama o etiqueta '$ref' en el servidor (¿falta git push servidor $ref?)"

  if [ "$PEGOTE_ENV" = prod ]; then
    git rev-parse -q --verify "refs/tags/$ref" >/dev/null || fail "Producción solo despliega etiquetas (vX.Y.Z)"
    grep -q " $commit " /srv/pegote/staging/deployed.log 2>/dev/null ||
      fail "El commit $commit no ha pasado por staging"
  fi

  dump="$BASE/backups/predeploy-$(date +%Y%m%d-%H%M%S)-${commit:0:7}.dump"
  docker compose exec -T db pg_dump -Fc -U odoo "$DB" >"$dump"
  echo "• Copia de la base: $dump"
  ls -1t "$BASE"/backups/predeploy-*.dump | tail -n +11 | xargs -r rm -f

  git checkout -q --detach "$commit"
  echo "• Código: $ref (${commit:0:7})"

  docker compose build -q odoo
  docker compose stop odoo
  docker compose run --rm -T odoo -c /etc/odoo/odoo.conf -d "$DB" --no-http \
    -u pegote_brand,pegote_art --stop-after-init --log-level=warn
  scripts/modules.sh prune "$DB"
  docker compose up -d odoo

  local i
  for i in $(seq 1 30); do
    if curl -fsS "http://127.0.0.1:$HTTP_PORT/web/health" >/dev/null 2>&1; then
      echo "$(date -Iseconds) $commit $ref" >>"$BASE/deployed.log"
      echo "✅ $PEGOTE_ENV: $ref (${commit:0:7}) desplegado"
      return
    fi
    sleep 2
  done
  fail "Odoo no responde en 127.0.0.1:$HTTP_PORT. Logs: docker compose logs --tail 100 odoo"
}

fail() {
  echo "❌ $*" >&2
  exit 1
}

main "$@"
exit
