import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, money } from "../api";
import { AddToCartButton, Stars } from "../components";
import type { ProductDetail, Review } from "../types";

export default function ProductPage() {
  const { id = "" } = useParams();
  const [product, setProduct] = useState<ProductDetail | null>(null);
  const [reviews, setReviews] = useState<Review[]>([]);
  const [criticalOnly, setCriticalOnly] = useState(false);
  const [imageIndex, setImageIndex] = useState(0);
  const [error, setError] = useState(false);

  useEffect(() => {
    setProduct(null);
    setImageIndex(0);
    setCriticalOnly(false);
    setError(false);
    api.product(id).then(setProduct).catch(() => setError(true));
    window.scrollTo({ top: 0 });
  }, [id]);

  useEffect(() => {
    api.reviews(id, criticalOnly).then(setReviews).catch(() => setReviews([]));
  }, [id, criticalOnly]);

  if (error) return <p className="notice">Product not found.</p>;
  if (!product) return <p className="notice">Loading…</p>;

  const image = product.images[imageIndex] ?? product.images[0];
  const specs = Object.entries(product.details).filter(
    ([, value]) => typeof value === "string" || typeof value === "number",
  );

  return (
    <div className="product">
      <nav className="breadcrumb">
        <Link to="/">All products</Link>
        {" › "}
        <Link to={`/?category=${encodeURIComponent(product.category)}`}>{product.category}</Link>
        {product.subcategory && (
          <>
            {" › "}
            <Link
              to={`/?category=${encodeURIComponent(product.category)}&subcategory=${encodeURIComponent(product.subcategory)}`}
            >
              {product.subcategory}
            </Link>
          </>
        )}
      </nav>

      <div className="product-top">
        <div className="gallery">
          <div className="gallery-main">
            <img src={image?.hi_res ?? image?.large ?? product.image_url} alt={product.title} />
          </div>
          {product.images.length > 1 && (
            <div className="gallery-thumbs">
              {product.images.map((img, i) => (
                <button key={i} className={i === imageIndex ? "active" : ""} onClick={() => setImageIndex(i)}>
                  <img src={img.thumb ?? img.large ?? ""} alt="" />
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="product-info">
          {product.brand && <div className="card-brand">{product.brand}</div>}
          <h1>{product.title}</h1>
          <Stars rating={product.average_rating} count={product.rating_count} />
          <div className="price price-large">{money(product.price)}</div>
          <AddToCartButton productId={product.id} />

          {product.features.length > 0 && (
            <>
              <h3>About this item</h3>
              <ul className="features">
                {product.features.map((f, i) => (
                  <li key={i}>{f}</li>
                ))}
              </ul>
            </>
          )}

          {product.issues.length > 0 && (
            <div className="issues">
              <h3>Problems reported by reviewers</h3>
              <ul>
                {product.issues.map((issue) => (
                  <li key={issue.tag}>
                    <span>{issue.label}</span>
                    <span className="hint">
                      {issue.mentions} of {issue.reviews_seen} reviews ({(issue.share * 100).toFixed(1)}%)
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>

      {product.description && (
        <section>
          <h2>Description</h2>
          <p className="description">{product.description}</p>
        </section>
      )}

      {specs.length > 0 && (
        <section>
          <h2>Specifications</h2>
          <table className="specs">
            <tbody>
              {specs.map(([name, value]) => (
                <tr key={name}>
                  <th>{name}</th>
                  <td>{String(value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      <section>
        <div className="results-header">
          <h2>Customer reviews</h2>
          <label className="option">
            <input type="checkbox" checked={criticalOnly} onChange={(e) => setCriticalOnly(e.target.checked)} />
            Critical reviews only
          </label>
        </div>
        {reviews.length === 0 && <p className="hint">No reviews to show.</p>}
        {reviews.map((review) => (
          <article key={review.id} className="review">
            <div className="review-head">
              <Stars rating={review.rating} />
              {review.title && <strong>{review.title}</strong>}
            </div>
            <div className="hint">
              {review.created_at}
              {review.verified_purchase && " · Verified purchase"}
              {review.helpful_votes > 0 && ` · ${review.helpful_votes} found this helpful`}
            </div>
            <p>{review.text.replace(/<br\s*\/?>/gi, "\n")}</p>
          </article>
        ))}
      </section>
    </div>
  );
}
