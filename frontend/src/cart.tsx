import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api } from "./api";
import type { Cart } from "./types";

interface CartContextValue {
  cart: Cart;
  add: (productId: string) => Promise<void>;
  setQuantity: (productId: string, quantity: number) => Promise<void>;
  refresh: () => void;
}

const EMPTY: Cart = { items: [], item_count: 0, total: 0 };
const CartContext = createContext<CartContextValue>({
  cart: EMPTY,
  add: async () => {},
  setQuantity: async () => {},
  refresh: () => {},
});

export function CartProvider({ children }: { children: ReactNode }) {
  const [cart, setCart] = useState<Cart>(EMPTY);

  const refresh = useCallback(() => {
    api.cart().then(setCart).catch(() => {});
  }, []);
  useEffect(() => {
    refresh();
  }, [refresh]);

  const add = useCallback(async (productId: string) => setCart(await api.addToCart(productId)), []);
  const setQuantity = useCallback(
    async (productId: string, quantity: number) => setCart(await api.setQuantity(productId, quantity)),
    [],
  );

  return <CartContext.Provider value={{ cart, add, setQuantity, refresh }}>{children}</CartContext.Provider>;
}

export const useCart = () => useContext(CartContext);
