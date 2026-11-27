"""Steady synthetic traffic, measured from the USER's side.

The SLIs used by the experiments come from here (job="loadgen"), not from the gateway,
because if every gateway pod were down the gateway would report nothing — while a real
user would still see errors.
"""

import asyncio
import os
import time

import httpx
from prometheus_client import Counter, Histogram, start_http_server

REQUESTS = Counter(
    "loadgen_requests_total",
    "Requests made by the load generator",
    ["outcome", "degraded"],  # outcome: success | error ; degraded: true | false
)
LATENCY = Histogram(
    "loadgen_request_duration_seconds",
    "Latency seen by the user",
    buckets=(0.025, 0.05, 0.1, 0.25, 0.5, 0.8, 1, 1.5, 2.5, 5),
)


async def one_request(client: httpx.AsyncClient, sku: str) -> None:
    started = time.perf_counter()
    outcome, degraded = "error", "false"
    try:
        response = await client.get(f"/api/products/{sku}")
        if response.status_code == 200:
            outcome = "success"
            degraded = "true" if response.json().get("degraded") else "false"
    except (httpx.HTTPError, ValueError):
        pass
    LATENCY.observe(time.perf_counter() - started)
    REQUESTS.labels(outcome, degraded).inc()


async def run(target: str, rps: float, max_in_flight: int = 200) -> None:
    skus = [f"sku-{i:03d}" for i in range(1, 21)]
    gate = asyncio.Semaphore(max_in_flight)

    async with httpx.AsyncClient(base_url=target, timeout=3.0) as client:

        async def worker(sku: str) -> None:
            async with gate:
                await one_request(client, sku)

        tick = 0
        while True:
            asyncio.create_task(worker(skus[tick % len(skus)]))
            tick += 1
            await asyncio.sleep(1.0 / rps)


def main() -> None:
    start_http_server(int(os.getenv("LOADGEN_METRICS_PORT", "9100")))
    target = os.getenv("TARGET_URL", "http://gateway")
    asyncio.run(run(target, float(os.getenv("LOADGEN_RPS", "20"))))


if __name__ == "__main__":
    main()
