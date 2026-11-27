#!/usr/bin/env bash
# Expose the lab's Prometheus on http://localhost:9090 for chaosctl.
exec kubectl -n chaos-lab port-forward svc/prometheus 9090:9090
