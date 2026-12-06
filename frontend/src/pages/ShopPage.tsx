import { useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import { ProductCard } from "../components";
import type { Category, Issue, ProductPage } from "../types";

const SORTS = [
  ["relevance", "Relevance"],
  ["popular", "Most reviewed"],
  ["rating", "Highest rated"],
  ["price_asc", "Price: low to high"],
  ["price_desc", "Price: high to low"],
];

export default function ShopPage() {
  const [params, setParams] = useSearchParams();
  const [categories, setCategories] = useState<Category[]>([]);
  const [issues, setIssues] = useState<Issue[]>([]);
  const [result, setResult] = useState<ProductPage | null>(null);
  const [error, setError] = useState<string | null>(null);

  const category = params.get("category");
  const subcategory = params.get("subcategory");
  const excluded = params.getAll("exclude_issues");
  const page = Number(params.get("page") ?? 1);

  useEffect(() => {
    api.categories().then(setCategories).catch(() => {});
    api.issues().then(setIssues).catch(() => {});
  }, []);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    api
      .products(params)
      .then((data) => !cancelled && setResult(data))
      .catch((e: Error) => !cancelled && setError(e.message));
    window.scrollTo({ top: 0 });
    return () => {
      cancelled = true;
    };
  }, [params]);

  /** Apply changes to the URL filters; null removes a key. Any change resets the page. */
  const update = (changes: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    next.delete("page");
    for (const [key, value] of Object.entries(changes)) {
      if (value === null || value === "") next.delete(key);
      else next.set(key, value);
    }
    setParams(next);
  };

  const toggleIssue = (tag: string) => {
    const next = new URLSearchParams(params);
    next.delete("page");
    next.delete("exclude_issues");
    const tags = excluded.includes(tag) ? excluded.filter((t) => t !== tag) : [...excluded, tag];
    tags.forEach((t) => next.append("exclude_issues", t));
    setParams(next);
  };

  const applyPrice = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    update({ min_price: String(form.get("min") ?? ""), max_price: String(form.get("max") ?? "") });
  };

  const pageCount = result ? Math.ceil(result.total / result.page_size) : 0;
  const heading = params.get("q") ? `Results for "${params.get("q")}"` : (subcategory ?? category ?? "All products");

  return (
    <div className="shop">
      <aside className="filters">
        <section>
          <h3>Category</h3>
          <ul className="category-list">
            <li>
              <button className={!category ? "active" : ""} onClick={() => update({ category: null, subcategory: null })}>
                All products
              </button>
            </li>
            {categories.map((c) => (
              <li key={c.name}>
                <button
                  className={category === c.name && !subcategory ? "active" : ""}
                  onClick={() => update({ category: c.name, subcategory: null })}
                >
                  {c.name} <span className="count">{c.count}</span>
                </button>
                {category === c.name && c.subcategories.length > 0 && (
                  <ul className="subcategory-list">
                    {c.subcategories.map((s) => (
                      <li key={s.name}>
                        <button
                          className={subcategory === s.name ? "active" : ""}
                          onClick={() => update({ subcategory: s.name })}
                        >
                          {s.name} <span className="count">{s.count}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </ul>
        </section>

        <section>
          <h3>Price</h3>
          <form
            className="price-form"
            onSubmit={applyPrice}
            key={`${params.get("min_price")}-${params.get("max_price")}`}
          >
            <input name="min" type="number" min="0" placeholder="Min" defaultValue={params.get("min_price") ?? ""} />
            <span>–</span>
            <input name="max" type="number" min="0" placeholder="Max" defaultValue={params.get("max_price") ?? ""} />
            <button className="btn">Go</button>
          </form>
        </section>

        <section>
          <h3>Customer rating</h3>
          {[null, "4.5", "4", "3.5"].map((value) => (
            <label key={value ?? "any"} className="option">
              <input
                type="radio"
                name="rating"
                checked={params.get("min_rating") === value}
                onChange={() => update({ min_rating: value })}
              />
              {value ? `${value} ★ & up` : "Any rating"}
            </label>
          ))}
        </section>

        <section>
          <h3>Hide products with</h3>
          <p className="hint">Based on problems reported in critical reviews.</p>
          {issues.map((issue) => (
            <label key={issue.tag} className="option" title={issue.description}>
              <input type="checkbox" checked={excluded.includes(issue.tag)} onChange={() => toggleIssue(issue.tag)} />
              {issue.label}
            </label>
          ))}
        </section>
      </aside>

      <main className="results">
        <div className="results-header">
          <div>
            <h1>{heading}</h1>
            {result && <p className="hint">{result.total.toLocaleString("en-US")} products</p>}
          </div>
          <select value={params.get("sort") ?? "relevance"} onChange={(e) => update({ sort: e.target.value })}>
            {SORTS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>

        {error && <p className="notice">Could not load products. Is the API running? ({error})</p>}
        {result && result.total === 0 && <p className="notice">No products match these filters.</p>}

        <div className="grid">{result?.items.map((p) => <ProductCard key={p.id} product={p} />)}</div>

        {pageCount > 1 && (
          <nav className="pagination">
            <button className="btn" disabled={page <= 1} onClick={() => setPage(params, setParams, page - 1)}>
              ← Previous
            </button>
            <span>
              Page {page} of {pageCount}
            </span>
            <button className="btn" disabled={page >= pageCount} onClick={() => setPage(params, setParams, page + 1)}>
              Next →
            </button>
          </nav>
        )}
      </main>
    </div>
  );
}

function setPage(params: URLSearchParams, setParams: (p: URLSearchParams) => void, page: number) {
  const next = new URLSearchParams(params);
  if (page <= 1) next.delete("page");
  else next.set("page", String(page));
  setParams(next);
}
