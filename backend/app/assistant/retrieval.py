"""Semantic search over products and reviews (the RAG part).

Vectors are built offline by scripts/build_index.py and loaded once. Queries are
embedded with the same local model, so search needs no API calls.
"""

import json
import threading
from functools import cached_property

import numpy as np
from fastembed import TextEmbedding

from ..db import ROOT

VECTOR_DIR = ROOT / "data" / "vectors"
MODEL_DIR = ROOT / "data" / "models"
MODEL_NAME = "BAAI/bge-small-en-v1.5"


class VectorIndex:
    def __init__(self):
        self._lock = threading.Lock()

    @cached_property
    def model(self) -> TextEmbedding:
        return TextEmbedding(MODEL_NAME, cache_dir=str(MODEL_DIR))

    @cached_property
    def products(self) -> tuple[np.ndarray, list[str]]:
        vectors = np.load(VECTOR_DIR / "products.npy").astype(np.float32)
        ids = json.loads((VECTOR_DIR / "products.json").read_text())
        return vectors, ids

    @cached_property
    def product_rows(self) -> dict[str, int]:
        return {pid: i for i, pid in enumerate(self.products[1])}

    @cached_property
    def reviews(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        vectors = np.load(VECTOR_DIR / "reviews.npy").astype(np.float32)
        meta = json.loads((VECTOR_DIR / "reviews.json").read_text())
        return vectors, np.array(meta["review_ids"]), np.array(meta["product_ids"])

    def embed_query(self, text: str) -> np.ndarray:
        with self._lock:  # the ONNX session is shared between request threads
            vector = next(iter(self.model.query_embed([text])))
        return vector / np.linalg.norm(vector)

    def rank_products(self, query: str, candidate_ids: list[str]) -> list[tuple[str, float]]:
        """Return candidate products sorted by semantic similarity to query."""
        vectors, ids = self.products
        rows = [self.product_rows[pid] for pid in candidate_ids if pid in self.product_rows]
        if not rows:
            return []
        scores = vectors[rows] @ self.embed_query(query)
        order = np.argsort(-scores)
        return [(ids[rows[i]], float(scores[i])) for i in order]

    def search_reviews(self, query: str, product_ids: list[str] | None, k: int) -> list[tuple[int, float]]:
        """Top-k (review_id, score). Limited to product_ids when given, else across all reviews."""
        vectors, review_ids, review_products = self.reviews
        if product_ids:
            mask = np.isin(review_products, product_ids)
            positions = np.flatnonzero(mask)
        else:
            positions = np.arange(len(review_ids))
        if positions.size == 0:
            return []
        scores = vectors[positions] @ self.embed_query(query)
        top = np.argsort(-scores)[:k]
        return [(int(review_ids[positions[i]]), float(scores[i])) for i in top]


index = VectorIndex()
