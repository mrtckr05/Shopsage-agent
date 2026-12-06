import { useState } from "react";
import { Link } from "react-router-dom";
import { money } from "./api";
import { useCart } from "./cart";
import type { ProductSummary } from "./types";

export function Stars({ rating, count }: { rating: number | null; count?: number | null }) {
  if (rating == null) return null;
  return (
    <span className="stars" title={`${rating} out of 5`}>
      <span className="stars-track">
        ★★★★★
        <span className="stars-fill" style={{ width: `${(rating / 5) * 100}%` }}>
          ★★★★★
        </span>
      </span>
      <span className="stars-text">
        {rating.toFixed(1)}
        {count != null && ` (${count.toLocaleString("en-US")})`}
      </span>
    </span>
  );
}

export function AddToCartButton({ productId }: { productId: string }) {
  const { add } = useCart();
  const [state, setState] = useState<"idle" | "adding" | "added">("idle");

  const onClick = async () => {
    setState("adding");
    try {
      await add(productId);
      setState("added");
      setTimeout(() => setState("idle"), 1200);
    } catch {
      setState("idle");
    }
  };

  return (
    <button className="btn btn-primary" onClick={onClick} disabled={state === "adding"}>
      {state === "added" ? "Added ✓" : "Add to cart"}
    </button>
  );
}

export function ProductCard({ product }: { product: ProductSummary }) {
  return (
    <article className="card">
      <Link to={`/product/${product.id}`} className="card-image">
        <img src={product.image_url} alt="" loading="lazy" />
      </Link>
      <div className="card-body">
        {product.brand && <div className="card-brand">{product.brand}</div>}
        <Link to={`/product/${product.id}`} className="card-title">
          {product.title}
        </Link>
        <Stars rating={product.average_rating} count={product.rating_count} />
        <div className="card-footer">
          <span className="price">{money(product.price)}</span>
          <AddToCartButton productId={product.id} />
        </div>
      </div>
    </article>
  );
}
