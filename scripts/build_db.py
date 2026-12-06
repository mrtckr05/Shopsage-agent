"""Build data/store.db (SQLite) from the files in data/raw/ (products, reviews, issues).

Usage:
    python scripts/build_db.py

The database is rebuilt from scratch on every run.
"""

import json
import sqlite3
from pathlib import Path

from issue_taxonomy import ISSUES

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
DB_PATH = ROOT / "data" / "store.db"

MIN_ISSUE_MENTIONS = 2  # a single complaint is not enough to flag a product

SCHEMA = """
CREATE TABLE products (
    id             TEXT PRIMARY KEY,
    title          TEXT NOT NULL,
    brand          TEXT,
    price          REAL NOT NULL,
    average_rating REAL,
    rating_count   INTEGER,
    category       TEXT NOT NULL,   -- e.g. "Headphones, Earbuds & Accessories"
    subcategory    TEXT,            -- e.g. "Headphones & Earbuds"
    category_path  TEXT NOT NULL,   -- full path joined with " > "
    description    TEXT,
    features       TEXT NOT NULL,   -- JSON list of strings
    details        TEXT NOT NULL,   -- JSON object of spec name -> value
    image_url      TEXT NOT NULL,   -- main image
    thumb_url      TEXT,
    images         TEXT NOT NULL    -- JSON list of {thumb, large, hi_res}
);
CREATE INDEX idx_products_category ON products(category, subcategory);
CREATE INDEX idx_products_price ON products(price);
CREATE INDEX idx_products_brand ON products(brand);

CREATE TABLE reviews (
    id                INTEGER PRIMARY KEY,
    product_id        TEXT NOT NULL REFERENCES products(id),
    rating            REAL NOT NULL,
    title             TEXT,
    text              TEXT NOT NULL,
    helpful_votes     INTEGER NOT NULL DEFAULT 0,
    verified_purchase INTEGER NOT NULL DEFAULT 0,
    created_at        TEXT             -- ISO date
);
CREATE INDEX idx_reviews_product ON reviews(product_id);

-- Problems shoppers may want to avoid (fixed list, see issue_taxonomy.py).
CREATE TABLE issues (
    tag         TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    description TEXT NOT NULL
);

-- How often critical (<= 3 star) reviews of a product mention each issue.
-- Counted over all reviews seen while streaming, not only the ones stored.
CREATE TABLE product_issues (
    product_id       TEXT NOT NULL REFERENCES products(id),
    issue            TEXT NOT NULL REFERENCES issues(tag),
    mentions         INTEGER NOT NULL,  -- critical reviews mentioning the issue
    reviews_seen     INTEGER NOT NULL,  -- all reviews seen for the product
    share            REAL NOT NULL,     -- mentions / reviews_seen
    PRIMARY KEY (product_id, issue)
) WITHOUT ROWID;
CREATE INDEX idx_product_issues_issue ON product_issues(issue, share);

-- Keyword search for the classic search bar.
CREATE VIRTUAL TABLE products_fts USING fts5(
    id UNINDEXED, title, brand, category_path, features, description,
    tokenize = 'porter unicode61'
);
"""


def read_jsonl(path: Path):
    with path.open(encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def iso_date(timestamp_ms):
    if not timestamp_ms:
        return None
    from datetime import datetime, timezone

    return datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc).date().isoformat()


def main():
    DB_PATH.unlink(missing_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)

    product_ids = set()
    for p in read_jsonl(RAW_DIR / "products.jsonl"):
        cats = p["categories"]
        category = cats[1]
        subcategory = cats[2] if len(cats) > 2 else None
        category_path = " > ".join(cats[1:])
        description = "\n\n".join(p["description"]) or None
        features = json.dumps(p["features"], ensure_ascii=False)
        main_image = p["images"][0]
        db.execute(
            "INSERT INTO products VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                p["id"], p["title"], p["brand"], p["price"],
                p["average_rating"], p["rating_number"],
                category, subcategory, category_path, description, features,
                json.dumps(p["details"], ensure_ascii=False),
                main_image.get("hi_res") or main_image["large"],
                main_image.get("thumb"),
                json.dumps(p["images"], ensure_ascii=False),
            ),
        )
        db.execute(
            "INSERT INTO products_fts VALUES (?,?,?,?,?,?)",
            (p["id"], p["title"], p["brand"] or "", category_path,
             " ".join(p["features"]), description or ""),
        )
        product_ids.add(p["id"])

    review_count = 0
    for r in read_jsonl(RAW_DIR / "reviews.jsonl"):
        if r["product_id"] not in product_ids or r["rating"] is None:
            continue
        db.execute(
            "INSERT INTO reviews (product_id, rating, title, text, helpful_votes,"
            " verified_purchase, created_at) VALUES (?,?,?,?,?,?,?)",
            (r["product_id"], r["rating"], r["title"] or None, r["text"],
             r["helpful_votes"], int(r["verified_purchase"]), iso_date(r["timestamp"])),
        )
        review_count += 1

    db.executemany("INSERT INTO issues VALUES (?,?,?)", [(t, l, d) for t, l, d, _ in ISSUES])
    issue_rows = 0
    for row in read_jsonl(RAW_DIR / "issues.jsonl"):
        if row["product_id"] not in product_ids:
            continue
        for issue, mentions in row["issues"].items():
            if mentions < MIN_ISSUE_MENTIONS:
                continue
            db.execute(
                "INSERT INTO product_issues VALUES (?,?,?,?,?)",
                (row["product_id"], issue, mentions, row["reviews_seen"],
                 round(mentions / row["reviews_seen"], 4)),
            )
            issue_rows += 1

    db.commit()
    db.execute("VACUUM")
    db.close()
    print(f"{DB_PATH}: {len(product_ids):,} products, {review_count:,} reviews, "
          f"{issue_rows:,} product-issue rows, "
          f"{DB_PATH.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
