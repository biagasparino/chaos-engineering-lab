# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

## [1.0.0] - 2026-11-26
### Added
- Target system: FastAPI gateway and inventory service plus a load generator, with timeouts,
  retries with exponential backoff and jitter, a circuit breaker and a graceful-degradation fallback.
- `chaosctl`: experiment runner with steady-state check, namespace guard rail, automatic abort on
  blast-radius breach, guaranteed cleanup, SLO verdicts (burn rate, error-budget use) and reports.
- Seven experiments: pod kill (inventory, gateway), network latency, packet loss, CPU stress,
  memory stress and node failure; Chaos Mesh manifests, a Schedule and a Workflow.
- SLO definitions measured from the user's point of view.
- kind cluster (3 workers), in-cluster Prometheus, helper scripts.
- GitHub Actions: CI and a nightly / manual / PR-label chaos run that publishes impact reports.
- English and Portuguese documentation with diagrams.
