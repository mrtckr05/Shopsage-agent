"""Stream a subset of Amazon Reviews 2023 (Electronics) without downloading the full files.

The full files are 5 GB (products) and 23 GB (reviews). This script reads only a
prefix of each over HTTP, keeps a filtered sample, and writes two small files:

    data/raw/products.jsonl
    data/raw/reviews.jsonl
    data/raw/issues.jsonl   (per product: counts of complaints by issue type)

Usage:
    python scripts/fetch_data.py [--meta-gb 0.6] [--review-gb 3.0]
                                 [--max-products 8000] [--reviews-per-product 15]
                                 [--reviews-only]
"""

import argparse
import collections
import json
import time
import urllib.request
from pathlib import Path

from issue_taxonomy import match_issues

BASE = "https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023/resolve/main/raw"
META_URL = f"{BASE}/meta_categories/meta_Electronics.jsonl"
REVIEW_URL = f"{BASE}/review_categories/Electronics.jsonl"

OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"

# Second-level categories that are not real products.
SKIP_CATEGORIES = {
    "Electronics Warranties",
    "samsung_tradein",
    "6 Month Financing",
    "New Arrivals - Electronics",
    "Electronics & Wireless Outlet",
}
MIN_RATINGS = 200
MAX_SHARE_PER_CATEGORY = 0.3  # no single category takes more than 30% of the store
MIN_REVIEW_CHARS = 30
REVIEW_POOL = 40  # collect up to this many per product and polarity, then keep the most helpful
CRITICAL_MAX_RATING = 3  # reviews with this rating or lower count as critical
CRITICAL_KEEP = 5  # critical reviews reserved per product


def stream_lines(url: str, max_bytes: float, label: str):
    """Yield raw lines from url until max_bytes have been read."""
    read = 0
    next_report = 100e6
    start = time.time()
    with urllib.request.urlopen(url) as resp:
        for line in resp:
            read += len(line)
            if read >= next_report:
                rate = read / 1e6 / (time.time() - start)
                print(f"  {label}: {read / 1e6:,.0f} MB read ({rate:.1f} MB/s)", flush=True)
                next_report += 100e6
            yield line
            if read >= max_bytes:
                return


def to_price(value):
    try:
        price = float(value)
    except (TypeError, ValueError):
        return None
    return price if price > 0 else None


def clean_product(raw: dict):
    """Return a trimmed product dict, or None if the item is not store-worthy."""
    price = to_price(raw.get("price"))
    cats = raw.get("categories") or []
    title = (raw.get("title") or "").strip()
    features = [f.strip() for f in (raw.get("features") or []) if f and f.strip()]
    description = [d.strip() for d in (raw.get("description") or []) if d and d.strip()]
    images = [
        {"thumb": i.get("thumb"), "large": i.get("large"), "hi_res": i.get("hi_res")}
        for i in (raw.get("images") or [])
        if i.get("large")
    ][:6]

    if not (price and title and images and raw.get("parent_asin")):
        return None
    if not (features or description):
        return None
    if (raw.get("rating_number") or 0) < MIN_RATINGS:
        return None
    if len(cats) < 2 or cats[0] != "Electronics" or cats[1] in SKIP_CATEGORIES:
        return None

    return {
        "id": raw["parent_asin"],
        "title": title,
        "brand": (raw.get("store") or "").strip() or None,
        "price": price,
        "average_rating": raw.get("average_rating"),
        "rating_number": raw.get("rating_number"),
        "categories": cats,
        "features": features,
        "description": description,
        "details": raw.get("details") or {},
        "images": images,
    }


def fetch_products(meta_gb: float, max_products: int) -> list[dict]:
    print(f"Reading first {meta_gb} GB of product metadata...", flush=True)
    candidates = {}
    seen = 0
    for line in stream_lines(META_URL, meta_gb * 1e9, "products"):
        seen += 1
        try:
            product = clean_product(json.loads(line))
        except json.JSONDecodeError:
            continue
        if product:
            candidates[product["id"]] = product
    print(f"  {seen:,} items scanned, {len(candidates):,} passed the filter")

    # Most-rated first, with a per-category cap so the store stays varied.
    cap = int(max_products * MAX_SHARE_PER_CATEGORY)
    per_category = collections.Counter()
    selected = []
    for product in sorted(candidates.values(), key=lambda p: -p["rating_number"]):
        category = product["categories"][1]
        if per_category[category] >= cap:
            continue
        per_category[category] += 1
        selected.append(product)
        if len(selected) >= max_products:
            break
    print(f"  selected {len(selected):,} products")
    for category, count in per_category.most_common():
        print(f"    {count:5d}  {category}")
    return selected


def fetch_reviews(product_ids: set[str], review_gb: float, per_product: int):
    """Return (reviews, issue_stats).

    Reviews: per product, up to CRITICAL_KEEP critical (<= 3 star) reviews plus
    positive ones up to per_product in total, most helpful first.
    Issue stats: per product, how many reviews were seen and how many critical
    reviews mention each issue from the taxonomy. Counted over every review in
    the stream, not only the ones kept.
    """
    print(f"Reading first {review_gb} GB of reviews...", flush=True)
    positive = collections.defaultdict(list)
    critical = collections.defaultdict(list)
    stats = {pid: {"seen": 0, "critical": 0, "issues": collections.Counter()} for pid in product_ids}

    for line in stream_lines(REVIEW_URL, review_gb * 1e9, "reviews"):
        try:
            raw = json.loads(line)
        except json.JSONDecodeError:
            continue
        pid = raw.get("parent_asin")
        rating = raw.get("rating")
        if pid not in product_ids or rating is None:
            continue
        title = (raw.get("title") or "").strip()
        text = (raw.get("text") or "").strip()
        is_critical = rating <= CRITICAL_MAX_RATING

        stats[pid]["seen"] += 1
        if is_critical:
            stats[pid]["critical"] += 1
            stats[pid]["issues"].update(match_issues(f"{title}. {text}"))

        pool = (critical if is_critical else positive)[pid]
        if len(text) < MIN_REVIEW_CHARS or len(pool) >= REVIEW_POOL:
            continue
        pool.append(
            {
                "product_id": pid,
                "rating": rating,
                "title": title,
                "text": text,
                "helpful_votes": raw.get("helpful_vote") or 0,
                "verified_purchase": bool(raw.get("verified_purchase")),
                "timestamp": raw.get("timestamp"),
            }
        )

    by_helpful = lambda r: -r["helpful_votes"]
    reviews = []
    without = 0
    for pid in product_ids:
        crit = sorted(critical.get(pid, []), key=by_helpful)
        pos = sorted(positive.get(pid, []), key=by_helpful)
        kept = crit[:CRITICAL_KEEP]
        kept += pos[: per_product - len(kept)]
        kept += crit[CRITICAL_KEEP : CRITICAL_KEEP + per_product - len(kept)]
        reviews.extend(kept)
        without += not kept

    issue_stats = [
        {"product_id": pid, "reviews_seen": s["seen"], "critical_seen": s["critical"], "issues": dict(s["issues"])}
        for pid, s in stats.items()
    ]
    n_critical = sum(r["rating"] <= CRITICAL_MAX_RATING for r in reviews)
    print(f"  kept {len(reviews):,} reviews ({n_critical:,} critical); {without:,} products have no reviews")
    return reviews, issue_stats


def write_jsonl(path: Path, rows: list[dict]):
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"  wrote {path} ({path.stat().st_size / 1e6:.1f} MB)")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--meta-gb", type=float, default=0.6)
    parser.add_argument("--review-gb", type=float, default=3.0)
    parser.add_argument("--max-products", type=int, default=8000)
    parser.add_argument("--reviews-per-product", type=int, default=15)
    parser.add_argument("--reviews-only", action="store_true",
                        help="reuse the existing products.jsonl and only re-read reviews")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if args.reviews_only:
        with (OUT_DIR / "products.jsonl").open(encoding="utf-8") as f:
            product_ids = {json.loads(line)["id"] for line in f}
        print(f"Reusing {len(product_ids):,} products from products.jsonl")
    else:
        products = fetch_products(args.meta_gb, args.max_products)
        write_jsonl(OUT_DIR / "products.jsonl", products)
        product_ids = {p["id"] for p in products}
    reviews, issue_stats = fetch_reviews(product_ids, args.review_gb, args.reviews_per_product)
    write_jsonl(OUT_DIR / "reviews.jsonl", reviews)
    write_jsonl(OUT_DIR / "issues.jsonl", issue_stats)


if __name__ == "__main__":
    main()
