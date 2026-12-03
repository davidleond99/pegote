#!/usr/bin/env bash
# Puerta de calidad: pre-commit (ruff, pylint-odoo, validación XML/PO…) + tests
# (incluido test_marca_blanca) + módulos de pegote_dev. La misma que ejecuta la CI.
# Uso: scripts/check.sh [--lint | --tests | --modules]
set -euo pipefail
cd "$(dirname "$0")/.."

MODE="${1:-all}"

lint() {
  if ! command -v pre-commit >/dev/null 2>&1; then
    echo "❌ Falta pre-commit (pip install pre-commit)" >&2
    exit 1
  fi
  echo "▶ pre-commit"
  # Ficheros versionados + nuevos aún sin añadir (los internos quedan fuera por .gitignore
  # y .git/info/exclude). --all-files solo vería los ya versionados.
  local files=()
  while IFS= read -r f; do
    [ -f "$f" ] && files+=("$f")
  done < <(git ls-files --cached --others --exclude-standard)
  local extra=()
  [ -n "${CI:-}" ] && extra+=(--show-diff-on-failure)  # en local el diff incluiría el trabajo sin añadir
  # `|| return` explícito: dentro de `lint && tests` bash ignora `set -e`.
  pre-commit run ${extra[@]+"${extra[@]}"} --color=always --files "${files[@]}" || return 1
  echo "✅ pre-commit en verde"
}

tests() {
  echo "▶ tests (pegote_art, pegote_brand; incluye test_marca_blanca)"
  scripts/test.sh
}

# Solo módulos de Pegote y sus dependencias en la BD local (scripts/modules.py).
# Sin pegote_dev (p. ej. en la CI) no hay nada que comprobar.
modules() {
  if ! docker compose exec -T db psql -U "${POSTGRES_USER:-odoo}" -lqt 2>/dev/null | cut -d'|' -f1 | grep -qw pegote_dev; then
    echo "▷ módulos: sin pegote_dev, se omite"
    return 0
  fi
  echo "▶ módulos de pegote_dev"
  scripts/modules.sh check pegote_dev
}

case "$MODE" in
  --lint) lint ;;
  --tests) tests ;;
  --modules) modules ;;
  all) lint && tests && modules || exit 1 ;;
  *) echo "Uso: $0 [--lint | --tests | --modules]" >&2; exit 2 ;;
esac
