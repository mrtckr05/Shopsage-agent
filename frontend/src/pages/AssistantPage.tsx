import { Fragment, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, streamChat, type ChatEvent } from "../api";
import { useCart } from "../cart";
import { ProductCard } from "../components";
import type { ProductSummary } from "../types";

const EXAMPLES = [
  "Wireless earbuds under $50 that don't keep disconnecting",
  "A quiet mechanical keyboard for the office",
  "Compare the two best-rated webcams under $80",
  "What do people say about the battery life of noise cancelling headphones?",
];
const STORAGE_KEY = "techbazaar_chat";

interface Step {
  name: string;
  args: Record<string, unknown>;
  summary?: string;
}

interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  products?: ProductSummary[];
  steps?: Step[];
  error?: boolean;
}

const TOOL_LABELS: Record<string, string> = {
  search_products: "Searching products",
  get_product_details: "Reading product details",
  search_reviews: "Reading customer reviews",
  add_to_cart: "Adding to cart",
  view_cart: "Checking your cart",
};

function loadMessages(): ChatMessage[] {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "[]");
  } catch {
    return [];
  }
}

function saveMessages(messages: ChatMessage[]) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(messages));
  } catch {
    /* storage unavailable: the chat still works, it just isn't remembered */
  }
}

export default function AssistantPage() {
  const [messages, setMessages] = useState<ChatMessage[]>(loadMessages);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [model, setModel] = useState("");
  const { refresh } = useCart();
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api.assistantInfo().then((info) => setModel(info.model)).catch(() => {});
  }, []);
  useEffect(() => {
    saveMessages(messages.filter((m) => !m.error));
  }, [messages]);
  useEffect(() => {
    // Braces matter: newer browsers return a Promise from scrollIntoView, and an effect
    // must not return anything but a cleanup function.
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  const send = async (text: string) => {
    const message = text.trim();
    if (!message || busy) return;
    const history = messages.filter((m) => !m.error).map(({ role, content }) => ({ role, content }));
    const reply: ChatMessage = { role: "assistant", content: "", steps: [] };
    setMessages((prev) => [...prev, { role: "user", content: message }, reply]);
    setInput("");
    setBusy(true);

    const update = (change: (m: ChatMessage) => ChatMessage) =>
      setMessages((prev) => [...prev.slice(0, -1), change(prev[prev.length - 1])]);

    let touchedCart = false;
    try {
      await streamChat(message, history, (event: ChatEvent) => {
        if (event.type === "tool_call") {
          if (event.name === "add_to_cart") touchedCart = true;
          update((m) => ({ ...m, steps: [...(m.steps ?? []), { name: event.name, args: event.args }] }));
        } else if (event.type === "tool_result") {
          update((m) => {
            const steps = [...(m.steps ?? [])];
            const open = steps.findLastIndex((s) => s.name === event.name && s.summary === undefined);
            if (open >= 0) steps[open] = { ...steps[open], summary: event.summary };
            return { ...m, steps };
          });
        } else if (event.type === "message") {
          update((m) => ({ ...m, content: event.text, products: event.products }));
        } else if (event.type === "error") {
          update((m) => ({ ...m, content: event.message, error: true }));
        }
      });
    } catch (e) {
      update((m) => ({ ...m, content: `Could not reach the assistant (${(e as Error).message}).`, error: true }));
    } finally {
      setBusy(false);
      if (touchedCart) refresh();
    }
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    send(input);
  };

  return (
    <div className="assistant">
      <div className="assistant-toolbar">
        <span className="hint">{model && `Model: ${model}`}</span>
        {messages.length > 0 && (
          <button className="btn btn-link" onClick={() => setMessages([])} disabled={busy}>
            New chat
          </button>
        )}
      </div>

      <div className="assistant-messages">
        {messages.length === 0 ? (
          <div className="assistant-empty">
            <h1>Find the right product with the AI assistant</h1>
            <p className="hint">Describe what you need in your own words, including what you want to avoid.</p>
            <div className="assistant-examples">
              {EXAMPLES.map((text) => (
                <button key={text} className="chip" onClick={() => send(text)}>
                  {text}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((m, i) => (
            <MessageView key={i} message={m} pending={busy && i === messages.length - 1} />
          ))
        )}
        <div ref={bottomRef} />
      </div>

      <form className="assistant-input" onSubmit={onSubmit}>
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="e.g. Over-ear headphones for flights under $150, nothing that hurts after an hour"
          disabled={busy}
          autoFocus
        />
        <button className="btn btn-primary" disabled={busy || !input.trim()}>
          {busy ? "Thinking…" : "Send"}
        </button>
      </form>
    </div>
  );
}

function MessageView({ message, pending }: { message: ChatMessage; pending: boolean }) {
  if (message.role === "user") {
    return <div className="bubble bubble-user">{message.content}</div>;
  }
  const products = message.products ?? [];
  return (
    <div className={`bubble bubble-assistant${message.error ? " bubble-error" : ""}`}>
      {(message.steps?.length ?? 0) > 0 && (
        <ul className="steps">
          {message.steps!.map((step, i) => (
            <li key={i} title={JSON.stringify(step.args, null, 1)}>
              <span className={step.summary === undefined ? "dot dot-active" : "dot"} />
              {TOOL_LABELS[step.name] ?? step.name}
              {step.summary && <span className="hint"> · {step.summary}</span>}
            </li>
          ))}
        </ul>
      )}
      {pending && !message.content && <p className="hint typing">Thinking…</p>}
      {message.content && <RichText text={message.content} products={products} />}
      {products.length > 0 && (
        <div className="chat-products">
          {products.map((p) => (
            <ProductCard key={p.id} product={p} />
          ))}
        </div>
      )}
    </div>
  );
}

/** Minimal markdown: paragraphs, bullet and numbered lists, **bold**, and [[product:ID]] links. */
function RichText({ text, products }: { text: string; products: ProductSummary[] }) {
  const byId = new Map(products.map((p) => [p.id, p]));
  const blocks = text.trim().split(/\n{2,}/);

  const inline = (line: string): ReactNode[] =>
    line.split(/(\*\*.+?\*\*|\[\[product:[A-Za-z0-9]+\]\])/g).map((part, i) => {
      const product = part.match(/^\[\[product:([A-Za-z0-9]+)\]\]$/);
      if (product) {
        const p = byId.get(product[1]);
        return p ? (
          <Link key={i} to={`/product/${p.id}`} className="product-ref">
            {shortTitle(p.title)}
          </Link>
        ) : null;
      }
      if (part.startsWith("**") && part.endsWith("**")) return <strong key={i}>{inline(part.slice(2, -2))}</strong>;
      return <Fragment key={i}>{part}</Fragment>;
    });

  return (
    <div className="rich-text">
      {blocks.map((block, i) => {
        const lines = block.split("\n").filter((l) => l.trim());
        const bullets = lines.every((l) => /^\s*([-*•]|\d+\.)\s+/.test(l));
        if (bullets) {
          const ordered = /^\s*\d+\./.test(lines[0]);
          const items = lines.map((l, j) => <li key={j}>{inline(l.replace(/^\s*([-*•]|\d+\.)\s+/, ""))}</li>);
          return ordered ? <ol key={i}>{items}</ol> : <ul key={i}>{items}</ul>;
        }
        return (
          <p key={i}>
            {lines.map((l, j) => (
              <Fragment key={j}>
                {j > 0 && <br />}
                {inline(l.replace(/^#+\s*/, ""))}
              </Fragment>
            ))}
          </p>
        );
      })}
    </div>
  );
}

function shortTitle(title: string) {
  const cut = title.split(/[,(|–-]/)[0].trim();
  return cut.length > 70 ? `${cut.slice(0, 67)}…` : cut;
}
