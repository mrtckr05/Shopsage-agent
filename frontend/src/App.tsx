import { useEffect, useState, type FormEvent } from "react";
import { Link, NavLink, Route, Routes, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { useCart } from "./cart";
import AssistantPage from "./pages/AssistantPage";
import CartPage from "./pages/CartPage";
import ProductPage from "./pages/ProductPage";
import ShopPage from "./pages/ShopPage";

function SearchBar() {
  const navigate = useNavigate();
  const location = useLocation();
  const [params] = useSearchParams();
  const current = location.pathname === "/" ? (params.get("q") ?? "") : "";
  const [text, setText] = useState(current);

  useEffect(() => setText(current), [current]);

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    const q = text.trim();
    navigate(q ? `/?q=${encodeURIComponent(q)}` : "/");
  };

  return (
    <form className="search" onSubmit={onSubmit}>
      <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search products" />
      <button className="btn btn-primary">Search</button>
    </form>
  );
}

export default function App() {
  const { cart } = useCart();

  return (
    <>
      <header className="header">
        <div className="header-inner">
          <Link to="/" className="logo">
            TechBazaar
          </Link>
          <SearchBar />
          <nav className="tabs">
            <NavLink to="/" end>
              Shop
            </NavLink>
            <NavLink to="/assistant">AI Assistant</NavLink>
            <NavLink to="/cart">
              Cart{cart.item_count > 0 && <span className="badge">{cart.item_count}</span>}
            </NavLink>
          </nav>
        </div>
      </header>
      <div className="page">
        <Routes>
          <Route path="/" element={<ShopPage />} />
          <Route path="/product/:id" element={<ProductPage />} />
          <Route path="/assistant" element={<AssistantPage />} />
          <Route path="/cart" element={<CartPage />} />
        </Routes>
      </div>
    </>
  );
}
