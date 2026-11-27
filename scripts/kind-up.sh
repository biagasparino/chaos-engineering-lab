#!/usr/bin/env bash
# Create the 3-worker kind cluster, build the app image, deploy the target system.
set -euo pipefail
cd "$(dirname "$0")/.."

kind create cluster --config kind/kind-config.yaml
docker build -t chaos-lab/shop:local app
kind load docker-image chaos-lab/shop:local --name chaos-lab
kubectl apply -k k8s
kubectl -n chaos-lab rollout status deploy/inventory deploy/gateway deploy/loadgen deploy/prometheus --timeout=180s
echo "Target system is up. Next: ./scripts/install-chaos-mesh.sh"
