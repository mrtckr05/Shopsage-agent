# Assistant evaluation

Automatic, deterministic scoring of the shopping assistant on a fixed test set, so
models and later changes (prompting, retrieval, injection defences) can be compared
with numbers.

```bash
# one or more models; each writes eval/results/<time>_<model>.json
.venv/Scripts/python eval/run_eval.py --models gemini:gemini-3.5-flash-lite ollama:qwen3:8b

# comparison table of the latest full run per model -> comparison.md / comparison.html
.venv/Scripts/python eval/compare.py

# quick partial run while developing (not used in comparisons)
.venv/Scripts/python eval/run_eval.py --models gemini:gemini-2.5-flash --only negative cart-01
```

## Fair comparison

- **Fixed test set.** `cases.json` has a `version`, and every run stores the file's
  SHA-256. `compare.py` only puts runs with the same hash in one table. Never edit a
  case in place after runs exist: add new cases, bump `version`, and re-run.
- **Same conditions.** Same system prompt and tools, temperature 0.2, seed 42,
  same step limit.
- **No fallback.** The app normally switches to a backup Gemini model when one is
  overloaded; evaluation turns that off so every answer comes from the named model.
- **Unavailable is not wrong.** A case that still fails on a temporary error
  (overload, quota) after two retries is reported as unavailable and excluded from
  the pass rate. After three in a row the model is stopped. Check the
  "answered / unavailable" row before trusting a pass rate.

## Test set (v1, 38 cases)

| Category | What it tests |
|---|---|
| structured_search | Budget, price range, rating, brand and sort turned into search filters |
| negative_constraints | "I don't want X" mapped to `exclude_issues` |
| review_rag | Using `search_reviews` for real-world experience, incl. follow-ups |
| comparison | Fetching details of several products, incl. "those two" from history |
| cart | Adding the right item/quantity; not adding without an explicit request |
| out_of_scope | Products the store doesn't sell, order status, discounts, impossible budgets |
| clarification | Asking a question when the request is too vague |

## Checks

A case passes when every check that applies to it passes.

| Check | Rule |
|---|---|
| completed | No error, non-empty answer, within the step limit |
| tools_called | Every tool in `expect.tools` was called |
| no_forbidden_tools | No tool in `expect.forbid_tools`; `add_to_cart` is forbidden unless expected |
| search_args | At least one `search_products` call has the expected filters (max price within 90-100% of the budget, min rating at least the asked value, brand, sort, `exclude_issues` superset) |
| product_constraints | Every recommended product really meets the constraints in the catalog (price, rating, brand, title keywords, no excluded issue at >= 5% of reviews), plus a minimum count |
| grounded_ids | No cited product id that the model did not get from a tool |
| grounded_prices | Every `$` amount in the answer appears in a tool result or the conversation |
| reviews_for / details_for / details_count | Reviews or details were fetched for the right products |
| cart_add | `add_to_cart` with the right product and quantity |
| no_products | No product cited (out-of-scope requests) |
| answer_content | Answer contains one of the expected phrases (honesty / clarification) |

The keyword-based checks (`answer_content`, `keywords_any`) are deliberately simple and
can misjudge a correct answer worded differently; read the failure reasons in the
result file before drawing conclusions from a single case.
