"""Gateway: calls inventory with a timeout, retries, a circuit breaker and a fallback.

Every mechanism here is a hypothesis that a chaos experiment tries to break:
  * timeout  -> a slow inventory must not hold requests hostage
  * retries  -> a dead pod or a lost packet should be invisible to the user
  * breaker  -> a sick dependency must not be hammered while it recovers
  * fallback -> when inventory is truly down we answer "degraded" instead of failing
"""

import asyncio
import os
from dataclasses import dataclass, field

import httpx
from fastapi import FastAPI, HTTPException
from prometheus_client import Counter

from .common import add_observability
from .resilience import CircuitBreaker, backoff_delay

app = FastAPI(title="Gateway")
add_observability(app)

INVENTORY_CALLS = Counter(
    "inventory_calls_total",
    "Calls from the gateway to inventory, by outcome",
    ["outcome"],  # ok | retried_ok | fallback | breaker_open
)


@dataclass
class Settings:
    inventory_url: str = field(default_factory=lambda: os.getenv("INVENTORY_URL", "http://inventory"))
    timeout: float = field(
        default_factory=lambda: float(os.getenv("INVENTORY_TIMEOUT_SECONDS", "0.5"))
    )
    retries: int = field(default_factory=lambda: int(os.getenv("INVENTORY_RETRIES", "2")))
    backoff: float = field(
        default_factory=lambda: float(os.getenv("INVENTORY_BACKOFF_SECONDS", "0.05"))
    )


class _UpstreamError(Exception):
    pass


class _NotFound(Exception):
    pass


@dataclass
class State:
    settings: Settings = field(default_factory=Settings)
    breaker: CircuitBreaker = field(
        default_factory=lambda: CircuitBreaker(
            failure_threshold=int(os.getenv("BREAKER_FAILURE_THRESHOLD", "5")),
            reset_after=float(os.getenv("BREAKER_RESET_SECONDS", "10")),
        )
    )
    client: httpx.AsyncClient | None = None
    sleep = staticmethod(asyncio.sleep)

    def get_client(self) -> httpx.AsyncClient:
        if self.client is None:
            # No keep-alive on purpose: each attempt opens a new connection, so kube-proxy
            # can send a retry to a *different* inventory pod. With a pooled connection a retry
            # would go straight back to the same (possibly dead) pod.
            self.client = httpx.AsyncClient(
                base_url=self.settings.inventory_url,
                timeout=self.settings.timeout,
                limits=httpx.Limits(max_keepalive_connections=0),
            )
        return self.client


state = State()


async def fetch_item(sku: str) -> tuple[dict | None, str]:
    """Return (item, outcome). item is None when the caller should serve the fallback."""
    if not state.breaker.allow():
        return None, "breaker_open"

    attempts = state.settings.retries + 1
    for attempt in range(attempts):
        try:
            response = await state.get_client().get(f"/items/{sku}")
            if response.status_code == 404:
                state.breaker.record_success()  # the dependency answered correctly
                raise _NotFound
            if response.status_code >= 500:
                raise _UpstreamError
            state.breaker.record_success()
            return response.json(), ("ok" if attempt == 0 else "retried_ok")
        except _NotFound:
            raise
        except (httpx.TimeoutException, httpx.TransportError, _UpstreamError):
            if attempt < attempts - 1:
                await state.sleep(backoff_delay(attempt, state.settings.backoff))

    state.breaker.record_failure()
    return None, "fallback"


@app.get("/api/products/{sku}")
async def get_product(sku: str):
    try:
        item, outcome = await fetch_item(sku)
    except _NotFound:
        raise HTTPException(status_code=404, detail="Unknown SKU") from None

    INVENTORY_CALLS.labels(outcome).inc()
    if item is None:
        # Graceful degradation: the page still renders, just without live stock.
        return {"sku": sku, "name": None, "stock": None, "degraded": True}
    return {**item, "degraded": False}
