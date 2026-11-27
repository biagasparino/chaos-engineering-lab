import httpx

from shop import inventory

from .conftest import run


def _get(path: str):
    async def _call():
        transport = httpx.ASGITransport(app=inventory.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://inventory") as client:
            return await client.get(path)

    return run(_call())


def test_known_sku_returns_stock():
    response = _get("/items/sku-001")
    assert response.status_code == 200
    assert response.json()["stock"] == 101


def test_unknown_sku_is_404():
    assert _get("/items/nope").status_code == 404


def test_health_and_metrics_endpoints():
    assert _get("/health/live").json() == {"status": "alive"}
    metrics = _get("/metrics").text
    assert "http_requests_total" in metrics
