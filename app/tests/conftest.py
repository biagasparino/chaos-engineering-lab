import asyncio

import httpx
import pytest

from shop import gateway
from shop.resilience import CircuitBreaker


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def fresh_gateway_state():
    """Every test gets a closed breaker, no real sleeping and no leftover client."""

    async def no_sleep(_seconds):
        return None

    gateway.state.breaker = CircuitBreaker(failure_threshold=3, reset_after=10.0)
    gateway.state.settings.retries = 2
    gateway.state.sleep = no_sleep
    gateway.state.client = None
    yield
    gateway.state.client = None


def use_inventory(handler):
    """Point the gateway at a fake inventory implemented by `handler(request) -> Response`."""
    gateway.state.client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://inventory"
    )


def call_gateway(sku: str = "sku-001"):
    async def _call():
        transport = httpx.ASGITransport(app=gateway.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
            return await client.get(f"/api/products/{sku}")

    return run(_call())
