#!/usr/bin/env bash
# Install Chaos Mesh (kind uses containerd) restricted to namespaces annotated chaos-mesh.org/inject=enabled.
set -euo pipefail

helm repo add chaos-mesh https://charts.chaos-mesh.org
helm repo update
helm upgrade --install chaos-mesh chaos-mesh/chaos-mesh \
  --namespace chaos-mesh --create-namespace \
  --set chaosDaemon.runtime=containerd \
  --set chaosDaemon.socketPath=/run/containerd/containerd.sock \
  --set controllerManager.enableFilterNamespace=true \
  --set dashboard.create=false \
  --wait --timeout 5m
kubectl -n chaos-mesh get pods
