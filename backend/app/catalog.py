"""Catalog queries.

Plain functions over a SQLite connection, with no web framework in them, so the
HTTP routes and the assistant's tools can call the same code.
"""

import json
import re
import sqlite3

from .schemas import (
    Category, Issue, IssueTag, ProductDetail, ProductIssue, ProductPage, ProductQuery,
    ProductSummary, Review, Subcategory,
)

SUMMARY_COLUMNS = (
    "p.id, p.title, p.brand, p.price, p.average_rating, p.rating_count, "
    "p.category, p.subcategory, p.image_url, p.thumb_url"
)

# Amazon promo tags ("Electronics Gift Guide ...") show up as tiny categories.
MIN_CATEGORY_SIZE = 30
MIN_SUBCATEGORY_SIZE = 10

SORTS = {
    "popular": "p.rating_count DESC",
    "rating": "p.average_rating DESC, p.rating_count DESC",
    "price_asc": "p.price ASC",
    "price_desc": "p.price DESC",
}
# bm25 column weights: id, title, brand, category_path, features, description
RELEVANCE = "bm25(products_fts, 0, 10, 5, 3, 1, 1)"


def fts_query(text: str) -> str | None:
    """Turn free text into a safe FTS5 query: all words required, last one a prefix."""
    words = re.findall(r"\w+", text.lower())
    if not words:
        return None
    quoted = [f'"{w}"' for w in words]
    quoted[-1] += "*"
    return " ".join(quoted)


def list_categories(db: sqlite3.Connection) -> list[Category]:
    rows = db.execute(
        "SELECT category, subcategory, COUNT(*) AS n FROM products GROUP BY category, subcategory"
    ).fetchall()
    totals: dict[str, int] = {}
    subs: dict[str, list[Subcategory]] = {}
    for row in rows:
        totals[row["category"]] = totals.get(row["category"], 0) + row["n"]
        if row["subcategory"] and row["n"] >= MIN_SUBCATEGORY_SIZE:
            subs.setdefault(row["category"], []).append(Subcategory(name=row["subcategory"], count=row["n"]))
    return [
        Category(name=name, count=count,
                 subcategories=sorted(subs.get(name, []), key=lambda s: -s.count))
        for name, count in sorted(totals.items(), key=lambda kv: -kv[1])
        if count >= MIN_CATEGORY_SIZE
    ]


def list_issues(db: sqlite3.Connection) -> list[Issue]:
    return [Issue(**dict(r)) for r in db.execute("SELECT tag, label, description FROM issues ORDER BY label")]


def build_filters(query: ProductQuery, use_keywords: bool = True) -> tuple[str, str, list]:
    """Return (joins, where_sql, params) for the structured filters in query."""
    joins, where, params = "", [], []

    match = fts_query(query.q) if (use_keywords and query.q) else None
    if match:
        joins = "JOIN products_fts ON products_fts.id = p.id"
        where.append("products_fts MATCH ?")
        params.append(match)

    for column, value in (("category", query.category), ("subcategory", query.subcategory),
                          ("brand", query.brand)):
        if value:
            where.append(f"p.{column} = ? COLLATE NOCASE")
            params.append(value)
    if query.min_price is not None:
        where.append("p.price >= ?")
        params.append(query.min_price)
    if query.max_price is not None:
        where.append("p.price <= ?")
        params.append(query.max_price)
    if query.min_rating is not None:
        where.append("p.average_rating >= ?")
        params.append(query.min_rating)
    if query.exclude_issues:
        marks = ",".join("?" * len(query.exclude_issues))
        where.append(
            f"p.id NOT IN (SELECT product_id FROM product_issues WHERE issue IN ({marks}) AND share >= ?)"
        )
        params += [IssueTag(tag).value for tag in query.exclude_issues] + [query.issue_threshold]

    where_sql = f"WHERE {' AND '.join(where)}" if where else ""
    return joins, where_sql, params


def search_products(db: sqlite3.Connection, query: ProductQuery) -> ProductPage:
    joins, where_sql, params = build_filters(query)
    has_match = bool(joins)
    if query.sort == "relevance":
        order = RELEVANCE if has_match else SORTS["popular"]
    else:
        order = SORTS[query.sort]

    total = db.execute(f"SELECT COUNT(*) FROM products p {joins} {where_sql}", params).fetchone()[0]
    rows = db.execute(
        f"SELECT {SUMMARY_COLUMNS} FROM products p {joins} {where_sql} ORDER BY {order} LIMIT ? OFFSET ?",
        params + [query.page_size, (query.page - 1) * query.page_size],
    ).fetchall()
    return ProductPage(
        items=[ProductSummary(**dict(r)) for r in rows],
        total=total, page=query.page, page_size=query.page_size,
    )


def get_summaries(db: sqlite3.Connection, product_ids: list[str]) -> dict[str, ProductSummary]:
    if not product_ids:
        return {}
    marks = ",".join("?" * len(product_ids))
    rows = db.execute(f"SELECT {SUMMARY_COLUMNS} FROM products p WHERE p.id IN ({marks})", product_ids)
    return {r["id"]: ProductSummary(**dict(r)) for r in rows}


def get_product_issues(db: sqlite3.Connection, product_id: str) -> list[ProductIssue]:
    rows = db.execute(
        "SELECT i.tag, i.label, pi.mentions, pi.reviews_seen, pi.share "
        "FROM product_issues pi JOIN issues i ON i.tag = pi.issue "
        "WHERE pi.product_id = ? ORDER BY pi.share DESC",
        (product_id,),
    )
    return [ProductIssue(**dict(r)) for r in rows]


def get_product(db: sqlite3.Connection, product_id: str) -> ProductDetail | None:
    row = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None:
        return None
    data = dict(row)
    for column in ("features", "details", "images"):
        data[column] = json.loads(data[column])
    return ProductDetail(**data, issues=get_product_issues(db, product_id))


def get_reviews(db: sqlite3.Connection, product_id: str, critical_only: bool = False,
                limit: int = 20) -> list[Review]:
    where = "AND rating <= 3" if critical_only else ""
    rows = db.execute(
        "SELECT id, rating, title, text, helpful_votes, verified_purchase, created_at "
        f"FROM reviews WHERE product_id = ? {where} ORDER BY helpful_votes DESC, id LIMIT ?",
        (product_id, limit),
    )
    return [Review(**dict(r)) for r in rows]
