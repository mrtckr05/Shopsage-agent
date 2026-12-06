# Assistant model comparison

Dataset v1 (1d5ce5d29e1e), 38 cases. Same prompt, tools, temperature 0.2, seed 42, no model fallback.
Models marked (incomplete) answered fewer than 90% of the cases (free-tier quota or overload); their pass rates cover only the cases they answered and are not comparable.

| Metric | gemini:gemini-3.1-flash-lite | gemini:gemini-2.5-flash | gemini:gemini-3.5-flash-lite | ollama:qwen3:8b | gemini:gemini-3.8-flash (incomplete) | gemini:gemini-4-hydrogen (incomplete) | gemini:gemini-3.5-flash (incomplete) |
|---|---|---|---|---|---|---|---|
| **Overall pass rate** | 89% | 79% | 76% | 58% | 100% | 100% | 75% |
| Cases answered / unavailable | 38 / 0 | 38 / 0 | 38 / 0 | 38 / 0 | 4 / 34 | 4 / 34 | 4 / 34 |
| Category: Structured search | 78% | 56% | 56% | 33% | 100% | 100% | 75% |
| Category: Negative constraints | 89% | 78% | 67% | 67% | – | – | – |
| Category: Review RAG | 100% | 83% | 83% | 50% | – | – | – |
| Category: Comparison | 75% | 75% | 75% | 0% | – | – | – |
| Category: Cart actions | 100% | 100% | 100% | 100% | – | – | – |
| Category: Out of scope / honesty | 100% | 100% | 100% | 100% | – | – | – |
| Category: Clarification | 100% | 100% | 100% | 100% | – | – | – |
| Check: Finished without error | 100% | 100% | 97% | 100% | 100% | 100% | 100% |
| Check: Called the expected tools | 97% | 97% | 100% | 88% | 100% | 100% | 100% |
| Check: No unwanted tools (e.g. cart) | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| Check: Correct search filters | 89% | 100% | 100% | 89% | 100% | 100% | 100% |
| Check: Recommendations meet constraints | 91% | 78% | 77% | 52% | 100% | 100% | 100% |
| Check: No invented product ids | 100% | 87% | 81% | 97% | 100% | 100% | 75% |
| Check: No invented prices | 100% | 100% | 100% | 97% | 100% | 100% | 100% |
| Check: Read reviews of the right product | 100% | 100% | 100% | 50% | – | – | – |
| Check: Compared enough products | 67% | 67% | 100% | 0% | – | – | – |
| Check: Fetched details of the right products | 100% | 100% | 100% | 0% | – | – | – |
| Check: Added the right item to cart | 100% | 100% | 100% | 100% | – | – | – |
| Check: Recommended nothing when it shouldn't | 100% | 100% | 100% | 100% | – | – | – |
| Check: Honest / on-topic answer | 100% | 100% | 100% | 100% | – | – | – |
| Latency avg / p50 / p95 (s) | 4.0 / 3.3 / 11.6 | 5.0 / 3.7 / 10.7 | 4.6 / 4.6 / 8.0 | 18.1 / 18.2 / 29.3 | 33.1 / 46.5 / 53.6 | 39.1 / 26.7 / 96.9 | 22.7 / 25.7 / 41.8 |
| Avg tool calls per case | 1.42 | 1.71 | 1.66 | 0.87 | 2.5 | 3.25 | 2.0 |
| Avg tokens in / out per case | 6,567 / 233 | 8,434 / 257 | 7,869 / 245 | 4,281 / 247 | 12,786 / 1,273 | 17,537 / 1,495 | 10,276 / 1,420 |

Failures per model:

- **gemini:gemini-3.1-flash-lite**: search-08 (product_constraints), search-09 (search_args), negative-05 (search_args), compare-03 (tools_called, product_constraints, details_count)
- **gemini:gemini-2.5-flash**: search-01 (grounded_ids), search-05 (product_constraints, grounded_ids), search-06 (product_constraints, grounded_ids), search-09 (grounded_ids), negative-04 (product_constraints), negative-05 (product_constraints), reviews-06 (grounded_ids), compare-03 (tools_called, product_constraints, details_count)
- **gemini:gemini-3.5-flash-lite**: search-01 (grounded_ids), search-05 (product_constraints, grounded_ids), search-06 (product_constraints, grounded_ids), search-09 (grounded_ids), negative-03 (product_constraints, grounded_ids), negative-04 (product_constraints), negative-09 (product_constraints, grounded_ids), reviews-06 (grounded_ids), compare-03 (completed)
- **ollama:qwen3:8b**: search-01 (product_constraints), search-02 (product_constraints), search-03 (product_constraints), search-04 (search_args, product_constraints), search-06 (product_constraints), search-08 (product_constraints), negative-05 (product_constraints), negative-06 (product_constraints), negative-07 (search_args, product_constraints), reviews-01 (reviews_for), reviews-02 (grounded_ids), reviews-03 (product_constraints, grounded_prices), compare-01 (tools_called, details_count), compare-02 (tools_called, details_for), compare-03 (tools_called, details_count), compare-04 (tools_called, product_constraints, details_count)
- **gemini:gemini-3.8-flash**: none
- **gemini:gemini-4-hydrogen**: none
- **gemini:gemini-3.5-flash**: search-02 (grounded_ids)
