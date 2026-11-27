"""Inventory service: the dependency that chaos experiments attack."""

from fastapi import FastAPI, HTTPException

from .common import add_observability

app = FastAPI(title="Inventory")
add_observability(app)

CATALOG = {
    f"sku-{i:03d}": {"sku": f"sku-{i:03d}", "name": f"Product {i}", "stock": 100 + i}
    for i in range(1, 21)
}


@app.get("/items/{sku}")
def get_item(sku: str):
    item = CATALOG.get(sku)
    if item is None:
        raise HTTPException(status_code=404, detail="Unknown SKU")
    return item
