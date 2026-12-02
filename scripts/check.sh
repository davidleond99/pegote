#!/usr/bin/env bash
# Puerta de calidad: pre-commit (ruff, pylint-odoo, validación XML/PO…) + tests
# (incluido test_marca_blanca). La misma que ejecuta la CI.
# Uso: scripts/check.sh [--lint | --tests]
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

case "$MODE" in
  --lint) lint ;;
  --tests) tests ;;
  all) lint && tests || exit 1 ;;
  *) echo "Uso: $0 [--lint | --tests]" >&2; exit 2 ;;
esac
