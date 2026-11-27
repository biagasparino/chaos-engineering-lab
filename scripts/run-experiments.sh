#!/usr/bin/env bash
# Run every experiment against the current cluster and write reports/.
set -euo pipefail
cd "$(dirname "$0")/.."

kubectl -n chaos-lab port-forward svc/prometheus 9090:9090 >/dev/null 2>&1 &
PF=$!
trap 'kill $PF 2>/dev/null || true' EXIT
sleep 3

pip install -q -e runner
chaosctl run --all --prom-url http://localhost:9090 --report-dir reports "$@"
