import httpx

from shop import gateway

from .conftest import call_gateway, use_inventory

ITEM = {"sku": "sku-001", "name": "Product 1", "stock": 101}


def test_happy_path_is_not_degraded():
    use_inventory(lambda request: httpx.Response(200, json=ITEM))
    response = call_gateway()
    assert response.status_code == 200
    assert response.json()["degraded"] is False
    assert response.json()["stock"] == 101


def test_a_transient_failure_is_hidden_by_a_retry():
    calls = {"n": 0}

    def flaky(request):
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("connection reset")  # e.g. the pod was just killed
        return httpx.Response(200, json=ITEM)

    use_inventory(flaky)
    response = call_gateway()
    assert response.status_code == 200
    assert response.json()["degraded"] is False
    assert calls["n"] == 2


def test_timeouts_are_retried_too():
    calls = {"n": 0}

    def slow_then_fast(request):
        calls["n"] += 1
        if calls["n"] < 3:
            raise httpx.ReadTimeout("too slow")
        return httpx.Response(200, json=ITEM)

    use_inventory(slow_then_fast)
    assert call_gateway().json()["degraded"] is False
    assert calls["n"] == 3


def test_when_inventory_is_down_the_user_gets_a_degraded_answer_not_an_error():
    use_inventory(lambda request: httpx.Response(503))
    response = call_gateway()
    assert response.status_code == 200
    body = response.json()
    assert body["degraded"] is True
    assert body["stock"] is None


def test_unknown_sku_is_a_404_and_is_not_retried():
    calls = {"n": 0}

    def not_found(request):
        calls["n"] += 1
        return httpx.Response(404)

    use_inventory(not_found)
    assert call_gateway("nope").status_code == 404
    assert calls["n"] == 1


def test_breaker_opens_and_stops_calling_a_failing_inventory():
    calls = {"n": 0}

    def down(request):
        calls["n"] += 1
        return httpx.Response(500)

    use_inventory(down)
    for _ in range(3):  # failure_threshold=3 in the test fixture
        assert call_gateway().json()["degraded"] is True
    calls_before = calls["n"]
    assert gateway.state.breaker.state == "open"

    response = call_gateway()
    assert response.json()["degraded"] is True
    assert calls["n"] == calls_before  # fast fail: inventory was not touched


def test_outcomes_are_exported_as_metrics():
    use_inventory(lambda request: httpx.Response(200, json=ITEM))
    call_gateway()
    import asyncio

    async def scrape():
        transport = httpx.ASGITransport(app=gateway.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
            return (await client.get("/metrics")).text

    assert 'inventory_calls_total{outcome="ok"}' in asyncio.run(scrape())
