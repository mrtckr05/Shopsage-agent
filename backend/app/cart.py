"""Cart operations. Carts are keyed by an anonymous session id sent by the browser."""

import sqlite3

from . import catalog
from .schemas import Cart, CartItem


def get_cart(app_db: sqlite3.Connection, store: sqlite3.Connection, session_id: str) -> Cart:
    rows = app_db.execute(
        "SELECT product_id, quantity FROM cart_items WHERE session_id = ?", (session_id,)
    ).fetchall()
    products = catalog.get_summaries(store, [r["product_id"] for r in rows])
    items = [
        CartItem(
            product=products[r["product_id"]],
            quantity=r["quantity"],
            line_total=round(products[r["product_id"]].price * r["quantity"], 2),
        )
        for r in rows
        if r["product_id"] in products
    ]
    return Cart(
        items=items,
        item_count=sum(i.quantity for i in items),
        total=round(sum(i.line_total for i in items), 2),
    )


def add_item(app_db: sqlite3.Connection, session_id: str, product_id: str, quantity: int = 1):
    app_db.execute(
        "INSERT INTO cart_items (session_id, product_id, quantity) VALUES (?, ?, ?) "
        "ON CONFLICT (session_id, product_id) DO UPDATE SET quantity = MIN(99, quantity + excluded.quantity)",
        (session_id, product_id, quantity),
    )


def set_quantity(app_db: sqlite3.Connection, session_id: str, product_id: str, quantity: int):
    if quantity <= 0:
        app_db.execute(
            "DELETE FROM cart_items WHERE session_id = ? AND product_id = ?", (session_id, product_id)
        )
    else:
        app_db.execute(
            "UPDATE cart_items SET quantity = ? WHERE session_id = ? AND product_id = ?",
            (quantity, session_id, product_id),
        )


def clear(app_db: sqlite3.Connection, session_id: str):
    app_db.execute("DELETE FROM cart_items WHERE session_id = ?", (session_id,))
