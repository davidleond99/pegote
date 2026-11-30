#!/usr/bin/env bash
# Puerta de calidad local. En P0.7 se añaden pre-commit y test_marca_blanca.
set -euo pipefail
cd "$(dirname "$0")/.."
scripts/test.sh
