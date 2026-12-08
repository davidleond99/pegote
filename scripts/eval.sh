#!/usr/bin/env bash
# Batería de conversaciones del asistente (P3.10) con el modelo de verdad, en una BD efímera.
# Necesita PEGOTE_CLAUDE_API_KEY en .env. Cuesta llamadas a la API (unas 35 conversaciones).
# Uso: scripts/eval.sh [fichero-de-log]   (por defecto: tarea/P3.10-bateria/eval-<fecha>.log)
set -euo pipefail
cd "$(dirname "$0")/.."

key="$(grep -E '^PEGOTE_CLAUDE_API_KEY=' .env 2>/dev/null | tail -1 | cut -d= -f2- || true)"
if [ -z "${PEGOTE_CLAUDE_API_KEY:-}${key}" ]; then
  echo "❌ Falta PEGOTE_CLAUDE_API_KEY en .env (ver .env.example)." >&2
  exit 1
fi

OUT="${1:-tarea/P3.10-bateria/eval-$(date +%Y%m%d-%H%M).log}"
mkdir -p "$(dirname "$OUT")"

set +e
PEGOTE_RUN_EVAL=1 scripts/test.sh /pegote_art:TestConversationEval 2>&1 | tee "$OUT"
status=${PIPESTATUS[0]}
set -e

ok=$(grep -c "EVAL OK" "$OUT" || true)
bad=$(grep -c "EVAL FALLA" "$OUT" || true)
echo "Escenarios: ${ok} bien, ${bad} mal. Log: ${OUT}"
if [ "$((ok + bad))" -eq 0 ]; then
  echo "❌ La batería no se ha ejecutado: revisa la clave." >&2
  exit 1
fi
exit "$status"
