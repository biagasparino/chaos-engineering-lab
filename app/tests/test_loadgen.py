import httpx
from prometheus_client import REGISTRY

from shop import loadgen

from .conftest import run


def _count(outcome: str, degraded: str) -> float:
    return REGISTRY.get_sample_value(
        "loadgen_requests_total", {"outcome": outcome, "degraded": degraded}
    ) or 0.0


def _request(handler):
    async def _call():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="http://gateway"
        ) as client:
            await loadgen.one_request(client, "sku-001")

    run(_call())


def test_success_is_counted_as_not_degraded():
    before = _count("success", "false")
    _request(lambda request: httpx.Response(200, json={"degraded": False}))
    assert _count("success", "false") == before + 1


def test_degraded_answers_are_a_success_but_flagged():
    before = _count("success", "true")
    _request(lambda request: httpx.Response(200, json={"degraded": True}))
    assert _count("success", "true") == before + 1


def test_server_errors_and_connection_failures_are_errors():
    before = _count("error", "false")
    _request(lambda request: httpx.Response(502))

    def boom(request):
        raise httpx.ConnectError("no route to host")

    _request(boom)
    assert _count("error", "false") == before + 2
