# ShopSage: an AI shopping assistant for e-commerce

ShopSage runs inside TechBazaar, a demo electronics store built on real Amazon
product and review data, with a
classic storefront and an **AI Assistant** tab where shoppers describe what they
need in plain English, including what they want to avoid.

The assistant is a tool-calling agent with retrieval (RAG) over product listings
and customer reviews. It runs on the Gemini API (free tier) or a local model through
Ollama, and comes with an evaluation suite for comparing models and changes.

## Features

- **Storefront:** search, category browsing, price and rating filters, product pages
  with reviews, cart.
- **"Hide products with" filters:** 18 problem types (short battery life, connection
  drops, breaks early, ...) mined from critical reviews, usable in the shop and by
  the assistant.
- **AI assistant:** turns requests into structured searches, excludes products with
  problems the shopper wants to avoid, reads reviews, compares products and adds to
  the cart. Tool steps stream live in the chat; recommended products appear as cards.
- **Grounding:** product ids the model did not get from a tool are removed from the
  answer, and every conversation is logged to `data/traces/`.
- **Evaluation:** 38 fixed test cases with deterministic checks and a multi-model
  comparison table (see [eval/README.md](eval/README.md)).

## Architecture

```
frontend/  React + Vite + TypeScript     storefront and chat UI
backend/   FastAPI + SQLite
  app/catalog.py, cart.py                plain query functions used by the API and the agent
  app/assistant/
    prompts.py    structured system prompt built from the live catalog
    tools.py      tools with Pydantic argument schemas (search, details, reviews, cart)
    retrieval.py  semantic search: local bge-small embeddings, hybrid with SQLite FTS5 (BM25)
    providers.py  Gemini and Ollama behind one interface, with retries and model fallback
    agent.py      tool loop, streaming events, citation check, trace logging
scripts/   data pipeline (download subset, build database, build vector index), terminal chat
eval/      test cases, runner, rescoring, comparison table
```

The storefront and the assistant call the same catalog and cart functions, so
whatever the assistant finds or adds is the same product and the same cart the shop
shows.

## Setup

Requirements: Python 3.12+ (developed on 3.14), Node 20+, Docker (optional),
a free Gemini API key from https://aistudio.google.com/apikey or Ollama.

### 1. Data (not in the repository, about 300 MB once built)

```bash
python -m venv .venv
.venv/Scripts/pip install -r backend/requirements.txt     # on macOS/Linux: .venv/bin/pip

# streams a subset of Amazon Reviews 2023 (Electronics): 8,000 products, ~98k reviews
.venv/Scripts/python scripts/fetch_data.py
.venv/Scripts/python scripts/build_db.py        # -> data/store.db
.venv/Scripts/python scripts/build_index.py     # -> data/vectors/ (local embeddings, ~40 min on CPU)
```

### 2. Configuration

```bash
cp .env.example .env    # then set GEMINI_API_KEY, or LLM_PROVIDER=ollama
```

### 3. Run

With Docker (one container, http://localhost:8080):

```bash
docker compose up -d --build
```

Or for development (API on :8000, Vite on :5173 with hot reload):

```bash
.venv/Scripts/python -m uvicorn backend.app.main:app --reload --port 8000
npm --prefix frontend install
npm --prefix frontend run dev
```

Terminal chat without the UI:

```bash
.venv/Scripts/python scripts/chat_cli.py "wireless earbuds under $50 that don't keep disconnecting"
```

## Evaluation

```bash
.venv/Scripts/python eval/run_eval.py --models gemini:gemini-3.1-flash-lite ollama:qwen3:8b
.venv/Scripts/python eval/compare.py     # -> eval/results/comparison.md / .html
```

Baseline (test set v1, 38 cases, models that answered every case):

| Model | Pass rate | Avg latency |
|---|---|---|
| Gemini 3.1 Flash-Lite | 89% | 4.0 s |
| Gemini 2.5 Flash | 79% | 5.0 s |
| Gemini 3.5 Flash-Lite | 76% | 4.6 s |
| Qwen3 8B (Ollama, local) | 58% | 18.1 s |

Full table and per-case results: [eval/results/comparison.md](eval/results/comparison.md).

## Data

Product and review data come from
[Amazon Reviews 2023](https://amazon-reviews-2023.github.io/) (McAuley Lab, UCSD),
which is intended for research use. The data is downloaded by the scripts and is not
included in this repository. Product images are loaded from Amazon's image servers.
