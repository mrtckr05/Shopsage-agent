"""Build the vector index used by the assistant's semantic search (RAG).

Embeds every product (title, category path, features) and every stored review
with a small local model (BAAI/bge-small-en-v1.5 via fastembed, no API needed)
and writes:

    data/vectors/products.npy      float16 [n_products, 384], L2-normalised
    data/vectors/products.json     product ids in the same row order
    data/vectors/reviews.npy       float16 [n_reviews, 384], L2-normalised
    data/vectors/reviews.json      {"review_ids": [...], "product_ids": [...]}

Run after scripts/build_db.py:
    python scripts/build_index.py
"""

import json
import sqlite3
import time
from pathlib import Path

import numpy as np
from fastembed import TextEmbedding

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "store.db"
OUT_DIR = ROOT / "data" / "vectors"
MODEL_DIR = ROOT / "data" / "models"
MODEL_NAME = "BAAI/bge-small-en-v1.5"

# ~4 chars per token. Longer texts cost much more (attention is quadratic) and the
# start of a review or product listing carries most of its meaning.
MAX_PRODUCT_CHARS = 900
MAX_REVIEW_CHARS = 700
BATCH = 64


def product_text(row) -> str:
    features = " ".join(json.loads(row["features"])[:6])
    parts = [row["title"], row["brand"] or "", row["category_path"], features]
    return " | ".join(p for p in parts if p)[:MAX_PRODUCT_CHARS]


def review_text(row) -> str:
    text = row["text"].replace("<br />", " ").replace("<br/>", " ")
    return f"{row['title'] or ''}. {text}"[:MAX_REVIEW_CHARS]


def embed(model: TextEmbedding, texts: list[str], label: str) -> np.ndarray:
    """Embed texts, processing them sorted by length so each batch needs little padding."""
    start = time.time()
    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
    matrix = np.zeros((len(texts), 384), dtype=np.float32)
    done = 0
    chunk = BATCH * 20
    for offset in range(0, len(order), chunk):
        idx = order[offset : offset + chunk]
        vectors = list(model.embed([texts[i] for i in idx], batch_size=BATCH))
        matrix[idx] = np.asarray(vectors, dtype=np.float32)
        done += len(idx)
        rate = done / (time.time() - start)
        print(f"  {label}: {done:,}/{len(texts):,} ({rate:.0f}/s)", flush=True)
    matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix.astype(np.float16)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    model = TextEmbedding(MODEL_NAME, cache_dir=str(MODEL_DIR))

    products = db.execute("SELECT id, title, brand, category_path, features FROM products ORDER BY id").fetchall()
    print(f"Embedding {len(products):,} products...", flush=True)
    np.save(OUT_DIR / "products.npy", embed(model, [product_text(r) for r in products], "products"))
    (OUT_DIR / "products.json").write_text(json.dumps([r["id"] for r in products]))

    reviews = db.execute("SELECT id, product_id, title, text FROM reviews ORDER BY id").fetchall()
    print(f"Embedding {len(reviews):,} reviews...", flush=True)
    np.save(OUT_DIR / "reviews.npy", embed(model, [review_text(r) for r in reviews], "reviews"))
    (OUT_DIR / "reviews.json").write_text(json.dumps({
        "review_ids": [r["id"] for r in reviews],
        "product_ids": [r["product_id"] for r in reviews],
    }))
    print("Done.")


if __name__ == "__main__":
    main()
