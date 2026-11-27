"""Minimal Prometheus HTTP API client (instant queries only)."""

from __future__ import annotations

import math

import httpx


class PromError(RuntimeError):
    pass


class PromClient:
    def __init__(self, base_url: str, client: httpx.Client | None = None, timeout: float = 10.0):
        self._base = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=timeout)

    def query(self, expr: str, at: float | None = None) -> float | None:
        """Return the first sample of an instant query, or None when there is no data."""
        params: dict[str, str] = {"query": expr}
        if at is not None:
            params["time"] = f"{at:.3f}"
        try:
            response = self._client.get(f"{self._base}/api/v1/query", params=params)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise PromError(f"Prometheus query failed: {exc}") from exc

        if payload.get("status") != "success":
            raise PromError(f"Prometheus returned an error: {payload.get('error', payload)}")
        result = payload["data"]["result"]
        if not result:
            return None
        value = float(result[0]["value"][1])
        return None if math.isnan(value) else value
