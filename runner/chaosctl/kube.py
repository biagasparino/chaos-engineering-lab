"""Thin kubectl wrapper. Everything goes through one injectable `runner` so it is testable."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Sequence

ALLOW_LABEL = "chaos-lab/allowed"


class KubeError(RuntimeError):
    pass


class Kube:
    def __init__(self, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run):
        self._runner = runner

    def _run(self, argv: Sequence[str]) -> str:
        proc = self._runner(list(argv), capture_output=True, text=True)
        if proc.returncode != 0:
            raise KubeError(f"{' '.join(argv)} failed: {(proc.stderr or proc.stdout).strip()}")
        return proc.stdout

    def namespace_allowed(self, namespace: str) -> bool:
        """Guard rail: only namespaces labelled chaos-lab/allowed=true may receive chaos."""
        out = self._run(["kubectl", "get", "namespace", namespace, "-o", "json"])
        labels = json.loads(out).get("metadata", {}).get("labels", {})
        return labels.get(ALLOW_LABEL) == "true"

    def apply(self, path: str) -> None:
        self._run(["kubectl", "apply", "-f", path])

    def delete(self, path: str) -> None:
        self._run(["kubectl", "delete", "-f", path, "--ignore-not-found", "--wait=true"])

    def exec(self, argv: Sequence[str]) -> None:
        self._run(argv)
