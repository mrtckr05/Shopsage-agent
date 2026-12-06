"""Tools the assistant can call.

Each tool is a Pydantic model for its arguments plus a plain function. The JSON
schema sent to the model is generated from the Pydantic model, so arguments are
validated with the same definition the model was shown.
"""

import json
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, ValidationError

from .. import cart, catalog
from ..schemas import IssueTag, ProductQuery
from .retrieval import index

ISSUE_DISPLAY_THRESHOLD = 0.03  # report an issue on a product when >= 3% of reviews mention it
RRF_K = 60
RELEVANCE_POOL = 40  # for non-relevance sorts, sort only the most relevant products...
RELEVANCE_MARGIN = 0.06  # ...whose semantic score is within this margin of the best match


@dataclass
class ToolContext:
    store: sqlite3.Connection
    app_db: sqlite3.Connection
    session_id: str
    seen_products: set[str] = field(default_factory=set)  # every product id shown to the model


# ---------------------------------------------------------------- arguments


class SearchProductsArgs(BaseModel):
    query: str = Field(
        description="What the shopper is looking for, in plain English, e.g. 'over-ear noise cancelling "
        "headphones for flights'. Used for keyword and semantic matching. Do not put price or "
        "rating limits here; use the dedicated fields.",
    )
    category: str | None = Field(None, description="Exact top-level category name from the store's category list.")
    subcategory: str | None = Field(None, description="Exact subcategory name from the store's category list.")
    brand: str | None = Field(None, description="Exact brand name. Only when the shopper asks for a brand.")
    min_price: float | None = Field(None, ge=0, description="Minimum price in USD.")
    max_price: float | None = Field(None, ge=0, description="Maximum price in USD.")
    min_rating: float | None = Field(None, ge=0, le=5, description="Minimum average star rating (0-5).")
    exclude_issues: list[IssueTag] = Field(
        default_factory=list,
        description="Problems the shopper wants to avoid. Products whose reviews often report them are removed.",
    )
    sort: Literal["best_match", "price_asc", "price_desc", "rating", "popular"] = Field(
        "best_match",
        description="best_match ranks by relevance. Other orders apply to the most relevant matches only.",
    )
    limit: int = Field(6, ge=1, le=10, description="Number of products to return.")


class ProductIdsArgs(BaseModel):
    product_ids: list[str] = Field(min_length=1, max_length=4, description="1 to 4 product ids from earlier results.")


class SearchReviewsArgs(BaseModel):
    question: str = Field(
        description="What to look for in customer reviews, e.g. 'battery life after a few months' or "
        "'comfortable for small ears'.",
    )
    product_ids: list[str] = Field(
        default_factory=list, max_length=5,
        description="Limit to these products (ids from earlier results). Empty searches all reviews in the store.",
    )
    limit: int = Field(6, ge=1, le=12, description="Number of review excerpts to return.")


class AddToCartArgs(BaseModel):
    product_id: str = Field(description="Product id from earlier results.")
    quantity: int = Field(1, ge=1, le=10)


class NoArgs(BaseModel):
    pass


# ---------------------------------------------------------------- helpers


def _issues_by_product(db: sqlite3.Connection, product_ids: list[str], threshold: float) -> dict[str, list[str]]:
    if not product_ids:
        return {}
    marks = ",".join("?" * len(product_ids))
    rows = db.execute(
        f"SELECT pi.product_id, i.label, pi.share FROM product_issues pi JOIN issues i ON i.tag = pi.issue "
        f"WHERE pi.product_id IN ({marks}) AND pi.share >= ? ORDER BY pi.share DESC",
        product_ids + [threshold],
    )
    result: dict[str, list[str]] = {}
    for row in rows:
        result.setdefault(row["product_id"], []).append(f"{row['label']} ({row['share'] * 100:.0f}% of reviews)")
    return result


def _fts_any(text: str) -> str | None:
    words = [w for w in re.findall(r"\w+", text.lower()) if len(w) > 1]
    return " OR ".join(f'"{w}"' for w in words) or None


def _short(text: str | None, limit: int) -> str:
    text = re.sub(r"<br\s*/?>", " ", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _product_line(row: sqlite3.Row, issues: list[str]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": _short(row["title"], 140),
        "brand": row["brand"],
        "price_usd": row["price"],
        "rating": row["average_rating"],
        "rating_count": row["rating_count"],
        "subcategory": row["subcategory"],
        "reported_issues": issues or "none notable",
    }


# ---------------------------------------------------------------- tools


def search_products(ctx: ToolContext, args: SearchProductsArgs) -> dict[str, Any]:
    filters = ProductQuery(
        category=args.category, subcategory=args.subcategory, brand=args.brand,
        min_price=args.min_price, max_price=args.max_price, min_rating=args.min_rating,
        exclude_issues=args.exclude_issues,
    )
    joins, where_sql, params = catalog.build_filters(filters, use_keywords=False)
    eligible = [r[0] for r in ctx.store.execute(f"SELECT p.id FROM products p {joins} {where_sql}", params)]
    if not eligible:
        return {"total_matching": 0, "products": [],
                "note": "No products match these filters. Try relaxing price, rating, category or exclusions."}

    # Hybrid ranking: reciprocal rank fusion of semantic and keyword (BM25) ranks.
    scores: dict[str, float] = {}
    semantic = index.rank_products(args.query, eligible)
    for rank, (pid, _) in enumerate(semantic[:300]):
        scores[pid] = scores.get(pid, 0) + 1 / (RRF_K + rank)
    match = _fts_any(args.query)
    if match:
        keyword_rows = ctx.store.execute(
            f"SELECT p.id FROM products p JOIN products_fts ON products_fts.id = p.id "
            f"{where_sql.replace('WHERE', 'WHERE products_fts MATCH ? AND', 1) if where_sql else 'WHERE products_fts MATCH ?'} "
            f"ORDER BY {catalog.RELEVANCE} LIMIT 300",
            [match] + params,
        )
        for rank, row in enumerate(keyword_rows):
            scores[row[0]] = scores.get(row[0], 0) + 1 / (RRF_K + rank)

    ranked = sorted(scores, key=lambda pid: -scores[pid])
    if args.sort != "best_match":
        # Re-sorting by price or rating must not surface loosely related items
        # (e.g. USB cables whose listing mentions "webcam"), so keep close matches only.
        similarity = dict(semantic)
        cutoff = semantic[0][1] - RELEVANCE_MARGIN
        ranked = [pid for pid in ranked[:RELEVANCE_POOL] if similarity.get(pid, 0) >= cutoff]
    marks = ",".join("?" * len(ranked))
    rows = {r["id"]: r for r in ctx.store.execute(f"SELECT * FROM products WHERE id IN ({marks})", ranked)}
    ordered = [rows[pid] for pid in ranked if pid in rows]
    sort_keys = {
        "price_asc": lambda r: r["price"],
        "price_desc": lambda r: -r["price"],
        "rating": lambda r: (-(r["average_rating"] or 0), -(r["rating_count"] or 0)),
        "popular": lambda r: -(r["rating_count"] or 0),
    }
    if args.sort in sort_keys:
        ordered.sort(key=sort_keys[args.sort])
    top = ordered[: args.limit]

    issues = _issues_by_product(ctx.store, [r["id"] for r in top], ISSUE_DISPLAY_THRESHOLD)
    ctx.seen_products.update(r["id"] for r in top)
    return {
        "total_matching": len(eligible),
        "products": [_product_line(r, issues.get(r["id"], [])) for r in top],
    }


def get_product_details(ctx: ToolContext, args: ProductIdsArgs) -> dict[str, Any]:
    results = []
    for pid in args.product_ids:
        product = catalog.get_product(ctx.store, pid)
        if product is None:
            results.append({"id": pid, "error": "No product with this id."})
            continue
        specs = {
            name: _short(str(value), 120)
            for name, value in list(product.details.items())[:20]
            if isinstance(value, (str, int, float)) and name not in ("Date First Available", "Best Sellers Rank")
        }
        rating_counts = dict(ctx.store.execute(
            "SELECT CAST(rating AS INTEGER), COUNT(*) FROM reviews WHERE product_id = ? GROUP BY 1", (pid,)
        ).fetchall())
        results.append({
            "id": product.id,
            "title": product.title,
            "brand": product.brand,
            "price_usd": product.price,
            "rating": product.average_rating,
            "rating_count": product.rating_count,
            "category": product.category_path,
            "features": [_short(f, 300) for f in product.features[:8]],
            "description": _short(product.description, 600) or None,
            "specs": specs,
            "reported_issues": [
                f"{i.label}: {i.mentions} of {i.reviews_seen} reviews ({i.share * 100:.1f}%)" for i in product.issues
            ] or "none notable",
            "stored_reviews_by_star": {f"{k} star": v for k, v in sorted(rating_counts.items(), reverse=True)},
        })
        ctx.seen_products.add(product.id)
    return {"products": results}


def search_reviews(ctx: ToolContext, args: SearchReviewsArgs) -> dict[str, Any]:
    product_ids = [pid for pid in args.product_ids if catalog.get_summaries(ctx.store, [pid])]
    if args.product_ids and not product_ids:
        return {"error": "None of these product ids exist."}

    if product_ids:
        # Spread the excerpts over the requested products instead of letting one dominate.
        per_product = max(2, -(-args.limit // len(product_ids)))
        hits = []
        for pid in product_ids:
            hits += index.search_reviews(args.question, [pid], per_product)
    else:
        hits = index.search_reviews(args.question, None, args.limit)

    by_id = {h[0]: h[1] for h in hits}
    if not by_id:
        return {"reviews": []}
    marks = ",".join("?" * len(by_id))
    rows = ctx.store.execute(
        f"SELECT r.id, r.product_id, r.rating, r.title, r.text, r.helpful_votes, p.title AS product_title "
        f"FROM reviews r JOIN products p ON p.id = r.product_id WHERE r.id IN ({marks})",
        list(by_id),
    ).fetchall()
    rows = sorted(rows, key=lambda r: -by_id[r["id"]])
    ctx.seen_products.update(r["product_id"] for r in rows)
    without_reviews = [
        pid for pid in product_ids
        if not ctx.store.execute("SELECT 1 FROM reviews WHERE product_id = ? LIMIT 1", (pid,)).fetchone()
    ]
    return {
        **({"note": f"No customer reviews are stored for: {', '.join(without_reviews)}."} if without_reviews else {}),
        "reviews": [
            {
                "product_id": r["product_id"],
                "product_title": _short(r["product_title"], 80),
                "stars": r["rating"],
                "title": r["title"],
                "excerpt": _short(r["text"], 500),
                "helpful_votes": r["helpful_votes"],
            }
            for r in rows
        ]
    }


def add_to_cart(ctx: ToolContext, args: AddToCartArgs) -> dict[str, Any]:
    if not catalog.get_summaries(ctx.store, [args.product_id]):
        return {"error": "No product with this id."}
    cart.add_item(ctx.app_db, ctx.session_id, args.product_id, args.quantity)
    ctx.app_db.commit()
    return {"ok": True, "cart": view_cart(ctx, NoArgs())}


def view_cart(ctx: ToolContext, _: NoArgs) -> dict[str, Any]:
    current = cart.get_cart(ctx.app_db, ctx.store, ctx.session_id)
    return {
        "items": [
            {"id": i.product.id, "title": _short(i.product.title, 80), "quantity": i.quantity, "line_total_usd": i.line_total}
            for i in current.items
        ],
        "total_usd": current.total,
    }


# ---------------------------------------------------------------- registry


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    fn: Callable[[ToolContext, Any], dict[str, Any]]

    def json_schema(self) -> dict[str, Any]:
        return inline_schema(self.args_model.model_json_schema())

    def run(self, ctx: ToolContext, raw_args: dict[str, Any]) -> dict[str, Any]:
        try:
            args = self.args_model.model_validate(raw_args or {})
        except ValidationError as e:
            errors = [f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()]
            return {"error": "Invalid arguments", "details": errors}
        return self.fn(ctx, args)


TOOLS = [
    Tool("search_products",
         "Search the store catalog. Combines a plain-English description with structured filters "
         "(category, price, rating, brand, problems to avoid). Returns matching products with ids.",
         SearchProductsArgs, search_products),
    Tool("get_product_details",
         "Full details for 1-4 products: features, specs, description and problems reported in reviews. "
         "Use it to compare products or answer questions about a specific product.",
         ProductIdsArgs, get_product_details),
    Tool("search_reviews",
         "Find customer review excerpts relevant to a question, for given products or across the store. "
         "Use it for real-world experience: comfort, durability, battery life, sound, ease of setup.",
         SearchReviewsArgs, search_reviews),
    Tool("add_to_cart",
         "Add a product to the shopper's cart. Only when the shopper explicitly asks to add it.",
         AddToCartArgs, add_to_cart),
    Tool("view_cart", "Show what is in the shopper's cart.", NoArgs, view_cart),
]
TOOLS_BY_NAME = {t.name: t for t in TOOLS}


def inline_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Resolve $refs and drop titles: LLM function schemas handle plain, self-contained JSON schema best."""
    defs = schema.get("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return resolve(defs[node["$ref"].split("/")[-1]])
            if "anyOf" in node:  # Optional[X] -> X; "null" is handled by not being required
                options = [o for o in node["anyOf"] if o.get("type") != "null"]
                if len(options) == 1:
                    merged = {**{k: v for k, v in node.items() if k != "anyOf"}, **resolve(options[0])}
                    return resolve(merged)
            return {k: resolve(v) for k, v in node.items() if k not in ("$defs", "title")}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    return resolve(schema)


def to_json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False)
