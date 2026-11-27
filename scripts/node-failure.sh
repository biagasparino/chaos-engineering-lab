#!/usr/bin/env bash
# Simulate a node failure on kind: stop a worker's container, later start it again.
#   node-failure.sh inject|recover
# NODE=<name> forces a node. Otherwise a worker that hosts neither Prometheus nor the load
# generator is chosen, so the measurement itself survives the experiment.
set -euo pipefail

CLUSTER="${CLUSTER:-chaos-lab}"
STATE_FILE="${STATE_FILE:-/tmp/${CLUSTER}-failed-node}"
action="${1:-}"

pick_node() {
  local busy
  busy=$(kubectl -n chaos-lab get pods -l 'app.kubernetes.io/name in (prometheus,loadgen)' \
    -o jsonpath='{range .items[*]}{.spec.nodeName}{"\n"}{end}')
  for node in $(kubectl get nodes -l '!node-role.kubernetes.io/control-plane' \
      -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}'); do
    if ! grep -qx "$node" <<<"$busy"; then
      echo "$node"
      return
    fi
  done
  echo "no worker is free of prometheus/loadgen; set NODE=<name>" >&2
  return 1
}

case "$action" in
  inject)
    node="${NODE:-$(pick_node)}"
    echo "$node" > "$STATE_FILE"
    echo "Stopping node ${node}"
    docker stop "${node}" >/dev/null
    ;;
  recover)
    node="${NODE:-$(cat "$STATE_FILE")}"
    echo "Starting node ${node}"
    docker start "${node}" >/dev/null
    kubectl wait --for=condition=Ready "node/${node}" --timeout=120s
    rm -f "$STATE_FILE"
    ;;
  *)
    echo "usage: $0 inject|recover" >&2
    exit 2
    ;;
esac
