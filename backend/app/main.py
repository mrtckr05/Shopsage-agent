"""HTTP API for the store.

Run from the project root:
    .venv/Scripts/python -m uvicorn backend.app.main:app --reload --port 8000
"""

import json
import sqlite3
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import cart, catalog
from .assistant.agent import run_agent
from .assistant.config import get_settings
from .assistant.providers import HistoryMessage, model_label
from .db import ROOT, get_app_db, get_store, init_app_db, open_app_db, open_store
from .schemas import (
    Cart, CartAdd, CartUpdate, Category, ChatRequest, Issue, ProductDetail, ProductPage, ProductQuery, Review,
)

FRONTEND_DIST = ROOT / "frontend" / "dist"

Store = Annotated[sqlite3.Connection, Depends(get_store)]
AppDb = Annotated[sqlite3.Connection, Depends(get_app_db)]
SessionId = Annotated[str, Header(alias="X-Session-Id", min_length=8, max_length=64)]


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_app_db()
    yield


app = FastAPI(title="TechBazaar API", lifespan=lifespan)
api = APIRouter(prefix="/api")


@api.get("/categories")
def categories(store: Store) -> list[Category]:
    return catalog.list_categories(store)


@api.get("/issues")
def issues(store: Store) -> list[Issue]:
    return catalog.list_issues(store)


@api.get("/products")
def products(store: Store, query: Annotated[ProductQuery, Query()]) -> ProductPage:
    return catalog.search_products(store, query)


@api.get("/products/{product_id}")
def product(store: Store, product_id: str) -> ProductDetail:
    found = catalog.get_product(store, product_id)
    if found is None:
        raise HTTPException(404, "Product not found")
    return found


@api.get("/products/{product_id}/reviews")
def reviews(store: Store, product_id: str, critical_only: bool = False,
            limit: Annotated[int, Query(ge=1, le=50)] = 20) -> list[Review]:
    return catalog.get_reviews(store, product_id, critical_only, limit)


@api.get("/cart")
def read_cart(store: Store, app_db: AppDb, session_id: SessionId) -> Cart:
    return cart.get_cart(app_db, store, session_id)


@api.post("/cart/items")
def add_to_cart(body: CartAdd, store: Store, app_db: AppDb, session_id: SessionId) -> Cart:
    if not catalog.get_summaries(store, [body.product_id]):
        raise HTTPException(404, "Product not found")
    cart.add_item(app_db, session_id, body.product_id, body.quantity)
    return cart.get_cart(app_db, store, session_id)


@api.put("/cart/items/{product_id}")
def update_cart_item(product_id: str, body: CartUpdate, store: Store, app_db: AppDb,
                     session_id: SessionId) -> Cart:
    cart.set_quantity(app_db, session_id, product_id, body.quantity)
    return cart.get_cart(app_db, store, session_id)


@api.delete("/cart")
def clear_cart(store: Store, app_db: AppDb, session_id: SessionId) -> Cart:
    cart.clear(app_db, session_id)
    return cart.get_cart(app_db, store, session_id)


@api.get("/assistant/info")
def assistant_info() -> dict[str, str]:
    return {"model": model_label(get_settings())}


@api.post("/assistant/chat")
def assistant_chat(body: ChatRequest, session_id: SessionId) -> StreamingResponse:
    """Run the assistant on one message and stream its progress as server-sent events."""
    history = [HistoryMessage(m.role, m.content) for m in body.history]

    def events():
        # Own connections: request dependencies are closed before a streamed body is sent.
        store, app_db = open_store(), open_app_db()
        try:
            for event in run_agent(store, app_db, session_id, history, body.message):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        finally:
            store.close()
            app_db.close()

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


app.include_router(api)

# When the frontend has been built (as in the Docker image), serve it from this
# same server so the whole site runs on one port. In development Vite serves it.
if FRONTEND_DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found")
        # Client-side routes (/product/..., /cart, /assistant) all load the app shell.
        return FileResponse(FRONTEND_DIST / "index.html")
