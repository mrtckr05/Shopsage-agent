import type { Cart, Category, Issue, ProductDetail, ProductPage, ProductSummary, Review } from "./types";

const SESSION_KEY = "techbazaar_session";

function sessionId(): string {
  let id = localStorage.getItem(SESSION_KEY);
  if (!id) {
    id = crypto.randomUUID();
    localStorage.setItem(SESSION_KEY, id);
  }
  return id;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", "X-Session-Id": sessionId(), ...init?.headers },
  });
  if (!res.ok) throw new Error(`Request failed (${res.status})`);
  return res.json();
}

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export const api = {
  categories: () => request<Category[]>("/categories"),
  issues: () => request<Issue[]>("/issues"),
  products: (params: URLSearchParams) => request<ProductPage>(`/products?${params}`),
  product: (id: string) => request<ProductDetail>(`/products/${id}`),
  reviews: (id: string, criticalOnly: boolean) =>
    request<Review[]>(`/products/${id}/reviews?critical_only=${criticalOnly}`),
  cart: () => request<Cart>("/cart"),
  addToCart: (productId: string, quantity = 1) =>
    request<Cart>("/cart/items", json("POST", { product_id: productId, quantity })),
  setQuantity: (productId: string, quantity: number) =>
    request<Cart>(`/cart/items/${productId}`, json("PUT", { quantity })),
  assistantInfo: () => request<{ model: string }>("/assistant/info"),
};

export type ChatEvent =
  | { type: "tool_call"; name: string; args: Record<string, unknown> }
  | { type: "tool_result"; name: string; summary: string }
  | { type: "message"; text: string; products: ProductSummary[] }
  | { type: "error"; message: string };

/** POST a chat message and call onEvent for each server-sent event until the stream ends. */
export async function streamChat(
  message: string,
  history: { role: "user" | "assistant"; content: string }[],
  onEvent: (event: ChatEvent) => void,
): Promise<void> {
  const res = await fetch("/api/assistant/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Session-Id": sessionId() },
    body: JSON.stringify({ message, history }),
  });
  if (!res.ok || !res.body) throw new Error(`Request failed (${res.status})`);

  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let end;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const chunk = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      const data = chunk
        .split("\n")
        .filter((line) => line.startsWith("data: "))
        .map((line) => line.slice(6))
        .join("\n");
      if (data) onEvent(JSON.parse(data));
    }
  }
}

export const money = (value: number) =>
  value.toLocaleString("en-US", { style: "currency", currency: "USD" });
