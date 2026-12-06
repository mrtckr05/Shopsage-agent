import { Link } from "react-router-dom";
import { money } from "../api";
import { useCart } from "../cart";

export default function CartPage() {
  const { cart, setQuantity } = useCart();

  if (cart.items.length === 0) {
    return (
      <div className="cart">
        <h1>Your cart</h1>
        <p className="notice">
          Your cart is empty. <Link to="/">Browse products</Link>
        </p>
      </div>
    );
  }

  return (
    <div className="cart">
      <h1>Your cart</h1>
      {cart.items.map(({ product, quantity, line_total }) => (
        <div key={product.id} className="cart-row">
          <Link to={`/product/${product.id}`} className="cart-image">
            <img src={product.thumb_url ?? product.image_url} alt="" />
          </Link>
          <div className="cart-title">
            <Link to={`/product/${product.id}`}>{product.title}</Link>
            <div className="hint">{money(product.price)} each</div>
          </div>
          <div className="quantity">
            <button className="btn" onClick={() => setQuantity(product.id, quantity - 1)} aria-label="Decrease">
              −
            </button>
            <span>{quantity}</span>
            <button className="btn" onClick={() => setQuantity(product.id, quantity + 1)} aria-label="Increase">
              +
            </button>
          </div>
          <div className="price">{money(line_total)}</div>
          <button className="btn btn-link" onClick={() => setQuantity(product.id, 0)}>
            Remove
          </button>
        </div>
      ))}
      <div className="cart-total">
        <span>
          Total ({cart.item_count} {cart.item_count === 1 ? "item" : "items"})
        </span>
        <span className="price price-large">{money(cart.total)}</span>
      </div>
      <p className="hint cart-note">This is a demo store. Checkout is not available.</p>
    </div>
  );
}
