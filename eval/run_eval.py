"""Run the assistant on the test set and score it with automatic checks.

Usage (from the project root):
    .venv/Scripts/python eval/run_eval.py --models gemini:gemini-3.5-flash-lite ollama:qwen3:8b
    .venv/Scripts/python eval/run_eval.py --models gemini:gemini-3.8-flash --only negative cart-01
    .venv/Scripts/python eval/compare.py          # comparison table of all saved runs

Without --models, the provider and model from .env are used.

Fair comparison: every model gets the same cases (eval/cases.json, identified by its
version and a content hash saved with each run), the same system prompt and tools,
temperature and a fixed seed, and no fallback to another model when it is busy.
A case that still fails on a temporary error after retries counts as "unavailable"
and is reported separately instead of as a wrong answer.

Writes one eval/results/<time>_<model>.json per model (every case: answer, tool
calls, check results). No LLM judges the answers: every check is a deterministic
rule, so runs are comparable and each failure has a concrete reason.
"""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import uuid
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CASES_PATH = ROOT / "eval" / "cases.json"
RESULTS_DIR = ROOT / "eval" / "results"
EVAL_TEMPERATURE = "0.2"
EVAL_SEED = "42"
ISSUE_THRESHOLD = 0.05  # same default the search tool uses for exclude_issues
PRICE_RE = re.compile(r"\$\s?(\d[\d,]*(?:\.\d{1,2})?)")
NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
BUDGET_WORDS = re.compile(r"(under|below|less than|up to|budget|over|above|within|around|max(imum)?|at most|cap)\W*$", re.I)


# ---------------------------------------------------------------- helpers


def numbers_in(value: Any) -> list[float]:
    """Every number inside a JSON-like value or string."""
    found: list[float] = []
    if isinstance(value, bool):
        return found
    if isinstance(value, (int, float)):
        found.append(float(value))
    elif isinstance(value, str):
        found += [float(n.replace(",", "")) for n in NUMBER_RE.findall(value)]
    elif isinstance(value, dict):
        for v in value.values():
            found += numbers_in(v)
    elif isinstance(value, list):
        for v in value:
            found += numbers_in(v)
    return found


def tool_calls(trace: dict) -> list[dict]:
    return [call for step in trace.get("steps", []) for call in step.get("tool_calls", [])]


def product_rows(store: sqlite3.Connection, ids: list[str]) -> dict[str, sqlite3.Row]:
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    return {r["id"]: r for r in store.execute(f"SELECT * FROM products WHERE id IN ({marks})", ids)}


def product_issues(store: sqlite3.Connection, pid: str) -> dict[str, float]:
    return dict(store.execute("SELECT issue, share FROM product_issues WHERE product_id = ?", (pid,)).fetchall())


# ---------------------------------------------------------------- checks
# Each check returns (passed, reason). Only checks that apply to a case are run.


def check_search_args(calls: list[dict], want: dict) -> tuple[bool, str]:
    searches = [c["args"] for c in calls if c["name"] == "search_products"]
    if not searches:
        return False, "search_products was not called"

    def satisfies(args: dict) -> list[str]:
        problems = []
        for key, expected in want.items():
            got = args.get(key)
            if key == "max_price":
                if got is None or not (expected * 0.9 <= float(got) <= expected + 0.01):
                    problems.append(f"max_price={got}, expected ~{expected}")
            elif key == "max_price_range":
                low, high = expected
                if got is None and args.get("max_price") is None:
                    problems.append("max_price missing")
                elif not (low <= float(args.get("max_price")) <= high):
                    problems.append(f"max_price={args.get('max_price')}, expected {low}-{high}")
            elif key == "min_price":
                if got is None or not (expected * 0.9 <= float(got) <= expected * 1.1):
                    problems.append(f"min_price={got}, expected ~{expected}")
            elif key == "min_rating":
                if got is None or float(got) < expected - 0.01:
                    problems.append(f"min_rating={got}, expected >= {expected}")
            elif key == "brand":
                if (got or "").lower() != expected.lower():
                    problems.append(f"brand={got!r}, expected {expected!r}")
            elif key == "exclude_issues":
                missing = set(expected) - set(got or [])
                if missing:
                    problems.append(f"exclude_issues={got}, missing {sorted(missing)}")
            elif got != expected:
                problems.append(f"{key}={got!r}, expected {expected!r}")
        return problems

    attempts = [satisfies(a) for a in searches]
    if any(not p for p in attempts):
        return True, ""
    best = min(attempts, key=len)
    return False, "; ".join(best)


def check_products(store: sqlite3.Connection, cited: list[str], want: dict) -> tuple[bool, str]:
    problems = []
    rows = product_rows(store, cited)
    if len(cited) < want.get("min_count", 0):
        problems.append(f"{len(cited)} product(s) cited, expected >= {want['min_count']}")
    for pid in cited:
        row = rows.get(pid)
        if row is None:
            problems.append(f"{pid}: not in catalog")
            continue
        title = row["title"].lower()
        if "max_price" in want and row["price"] > want["max_price"] + 0.01:
            problems.append(f"{pid}: price {row['price']} > {want['max_price']}")
        if "min_price" in want and row["price"] < want["min_price"] - 0.01:
            problems.append(f"{pid}: price {row['price']} < {want['min_price']}")
        if "min_rating" in want and (row["average_rating"] or 0) < want["min_rating"] - 0.01:
            problems.append(f"{pid}: rating {row['average_rating']} < {want['min_rating']}")
        if "brand" in want and (row["brand"] or "").lower() != want["brand"].lower():
            problems.append(f"{pid}: brand {row['brand']!r}")
        if "keywords_any" in want and not any(k in title for k in want["keywords_any"]):
            problems.append(f"{pid}: title matches none of {want['keywords_any']}")
        if "exclude_issues" in want:
            issues = product_issues(store, pid)
            bad = [f"{tag} {issues[tag]:.0%}" for tag in want["exclude_issues"] if issues.get(tag, 0) >= ISSUE_THRESHOLD]
            if bad:
                problems.append(f"{pid}: has excluded issue(s) {', '.join(bad)}")
    return not problems, "; ".join(problems)


def check_prices(answer: str, trace: dict, case: dict) -> tuple[bool, str]:
    """Every $ amount in the answer must come from a tool result or the conversation."""
    allowed = numbers_in([c.get("output") for c in tool_calls(trace)])
    allowed += numbers_in(case["message"]) + numbers_in([m["content"] for m in case.get("history", [])])
    unknown = []
    for match in PRICE_RE.finditer(answer):
        raw = match.group(1)
        # Budgets the assistant suggests ("under $30", "up to $100") are not product prices.
        if BUDGET_WORDS.search(answer[max(0, match.start() - 20):match.start()]):
            continue
        amount = float(raw.replace(",", ""))
        tolerance = 0.011 if "." in raw else 1.0  # "$65" may round a $64.99 price
        if not any(abs(amount - a) <= tolerance for a in allowed):
            unknown.append(f"${raw}")
    return not unknown, ("amounts not found in tool results: " + ", ".join(unknown)) if unknown else ""


def evaluate(store: sqlite3.Connection, case: dict, trace: dict, answer: str, cited: list[str]) -> dict[str, tuple[bool, str]]:
    want = case.get("expect", {})
    calls = tool_calls(trace)
    called = {c["name"] for c in calls}
    checks: dict[str, tuple[bool, str]] = {}

    ok = not trace.get("error") and bool(answer.strip()) and trace.get("stopped") != "max_steps"
    checks["completed"] = (ok, trace.get("error") or trace.get("stopped") or ("empty answer" if not answer.strip() else ""))
    if not ok:
        return checks

    if want.get("tools"):
        missing = [t for t in want["tools"] if t not in called]
        checks["tools_called"] = (not missing, f"missing {missing}, called {sorted(called)}" if missing else "")

    forbidden = set(want.get("forbid_tools", []))
    if "add_to_cart" not in want.get("tools", []):
        forbidden.add("add_to_cart")  # nothing goes in the cart unless the shopper asked
    used = sorted(forbidden & called)
    checks["no_forbidden_tools"] = (not used, f"called {used}" if used else "")

    if "search" in want:
        checks["search_args"] = check_search_args(calls, want["search"])

    if "products" in want:
        checks["product_constraints"] = check_products(store, cited, want["products"])

    if want.get("no_products"):
        checks["no_products"] = (not cited, f"cited {cited}" if cited else "")

    if "reviews_for" in want:
        asked = {pid for c in calls if c["name"] == "search_reviews" for pid in c["args"].get("product_ids", [])}
        missing = [p for p in want["reviews_for"] if p not in asked]
        checks["reviews_for"] = (not missing, f"search_reviews never covered {missing}" if missing else "")

    detail_calls = [c["args"].get("product_ids", []) for c in calls if c["name"] == "get_product_details"]
    detailed = {pid for ids in detail_calls for pid in ids}
    if "details_for" in want:
        missing = [p for p in want["details_for"] if p not in detailed]
        checks["details_for"] = (not missing, f"details never fetched for {missing}" if missing else "")
    if "details_min_products" in want:
        n = want["details_min_products"]
        checks["details_count"] = (len(detailed) >= n, f"details for {len(detailed)} product(s), expected >= {n}")

    if "cart_add" in want:
        target = want["cart_add"]
        adds = [c["args"] for c in calls if c["name"] == "add_to_cart"]
        hit = any(a.get("product_id") == target["product_id"] and int(a.get("quantity", 1)) == target.get("quantity", 1)
                  for a in adds)
        checks["cart_add"] = (hit, "" if hit else f"add_to_cart calls: {adds}")

    if "answer_any" in want:
        text = answer.lower()
        hit = any(k.lower() in text for k in want["answer_any"])
        checks["answer_content"] = (hit, "" if hit else f"answer contains none of {want['answer_any']}")

    checks["grounded_ids"] = (not trace.get("unverified_citations"),
                              f"unverified ids {trace.get('unverified_citations')}" if trace.get("unverified_citations") else "")
    checks["grounded_prices"] = check_prices(answer, trace, case)
    return checks


# ---------------------------------------------------------------- runner


def run_case(case: dict, run_agent, HistoryMessage, open_store, open_app_db) -> tuple[dict, str, list[str]]:
    session = f"eval-{uuid.uuid4().hex[:12]}"
    history = [HistoryMessage(m["role"], m["content"]) for m in case.get("history", [])]
    traces: list[dict] = []
    answer, cited = "", []
    store, app_db = open_store(), open_app_db()
    try:
        for event in run_agent(store, app_db, session, history, case["message"], source="eval", on_trace=traces.append):
            if event["type"] == "message":
                answer = event["text"]
                cited = [p["id"] for p in event["products"]]
    finally:
        app_db.execute("DELETE FROM cart_items WHERE session_id = ?", (session,))
        app_db.commit()
        store.close()
        app_db.close()
    return traces[0] if traces else {"error": "no trace"}, answer, cited


def is_transient(trace: dict) -> bool:
    error = (trace.get("error") or "").lower()
    return any(word in error for word in ("rate limit", "overloaded", "503", "429", "timed out", "unavailable"))


def is_quota(trace: dict) -> bool:
    return "rate limit" in (trace.get("error") or "").lower()


def dataset_info() -> tuple[list[dict], dict]:
    raw = CASES_PATH.read_bytes()
    data = json.loads(raw)
    info = {"version": data.get("version", "unversioned"), "sha256": hashlib.sha256(raw).hexdigest()[:12],
            "cases": len(data["cases"])}
    return data["cases"], info


def configure(spec: str):
    """Point the assistant at one model ("gemini:<model>" or "ollama:<model>") with evaluation settings."""
    provider, _, model = spec.partition(":")
    if provider not in ("gemini", "ollama") or not model:
        raise SystemExit(f"Bad model spec {spec!r}; use gemini:<model> or ollama:<model>")
    os.environ["LLM_PROVIDER"] = provider
    os.environ["GEMINI_MODEL" if provider == "gemini" else "OLLAMA_MODEL"] = model
    os.environ["GEMINI_FALLBACK_MODELS"] = ""  # never answer with a different model during evaluation
    os.environ["ASSISTANT_TEMPERATURE"] = EVAL_TEMPERATURE
    os.environ["ASSISTANT_SEED"] = EVAL_SEED
    from backend.app.assistant.config import get_settings
    get_settings.cache_clear()


def run_model(spec: str, cases: list[dict], dataset: dict, sleep: float, label: str) -> Path:
    from backend.app.assistant.agent import run_agent
    from backend.app.assistant.config import get_settings
    from backend.app.assistant.providers import HistoryMessage, model_label
    from backend.app.db import open_app_db, open_store

    configure(spec)
    settings = get_settings()
    name = model_label(settings)
    print(f"\n##### {name}: {len(cases)} case(s), dataset {dataset['version']} ({dataset['sha256']})\n")

    store = open_store()
    results = []
    quota_streak = 0
    for i, case in enumerate(cases, 1):
        trace, answer, cited = run_case(case, run_agent, HistoryMessage, open_store, open_app_db)
        for wait in (20, 60):  # temporary overload or per-minute quota: back off and retry
            if not is_transient(trace):
                break
            print(f"  {case['id']}: temporary error, retrying in {wait}s ({trace.get('error')})")
            time.sleep(wait)
            trace, answer, cited = run_case(case, run_agent, HistoryMessage, open_store, open_app_db)

        unavailable = is_transient(trace)
        quota_streak = quota_streak + 1 if unavailable else 0
        checks = {} if unavailable else evaluate(store, case, trace, answer, cited)
        passed = (not unavailable) and all(ok for ok, _ in checks.values())
        status = "N/A " if unavailable else ("PASS" if passed else "FAIL")
        print(f"[{i:2d}/{len(cases)}] {status}  {case['id']:<12} {trace.get('duration_s', 0):5.1f}s")
        if unavailable:
            print(f"         - unavailable: {trace.get('error')}")
        for check, (ok, why) in checks.items():
            if not ok:
                print(f"         - {check}: {why}")
        results.append({
            "id": case["id"], "category": case["category"], "message": case["message"],
            "passed": passed, "unavailable": unavailable,
            "checks": {k: {"ok": ok, "reason": why} for k, (ok, why) in checks.items()},
            "answer": answer, "cited": cited,
            "tool_calls": [{"name": c["name"], "args": c["args"], "summary": c.get("summary")} for c in tool_calls(trace)],
            "model_used": trace.get("model_used"), "duration_s": trace.get("duration_s"),
            "usage": trace.get("usage", {}), "error": trace.get("error"),
            "trace": trace,  # full record incl. tool outputs, so eval/rescore.py can re-check without re-running
        })
        if quota_streak >= 3:
            print("  Three unavailable cases in a row (quota used up or model overloaded). Stopping this model.")
            for rest in cases[i:]:
                results.append({"id": rest["id"], "category": rest["category"], "message": rest["message"],
                                "passed": False, "unavailable": True, "checks": {}, "answer": "", "cited": [],
                                "tool_calls": [], "model_used": None, "duration_s": None, "usage": {},
                                "error": "skipped: model unavailable"})
            break
        if i < len(cases):
            time.sleep(sleep)
    store.close()

    summary = summarize(results)
    print_summary(summary, name)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stem = f"{datetime.now():%Y%m%d-%H%M%S}_{name.replace(':', '_').replace('/', '_')}"
    if label:
        stem += f"_{label}"
    path = RESULTS_DIR / f"{stem}.json"
    path.write_text(json.dumps({
        "model": name, "provider": settings.provider, "time": datetime.now().isoformat(), "dataset": dataset,
        "settings": {"temperature": settings.temperature, "seed": settings.seed, "max_steps": settings.max_steps,
                     "fallback": False},
        "partial": len(cases) < dataset["cases"],
        "summary": summary, "results": results,
    }, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {path.relative_to(ROOT)}")
    return path


def main():
    parser = argparse.ArgumentParser(description="Evaluate the shopping assistant on eval/cases.json")
    parser.add_argument("--models", nargs="*", help="models to evaluate, e.g. gemini:gemini-3.8-flash ollama:qwen3:8b")
    parser.add_argument("--only", nargs="*", help="case ids or categories (prefix match); partial runs are not compared")
    parser.add_argument("--sleep", type=float, default=4.0, help="seconds between cases (free-tier rate limits)")
    parser.add_argument("--label", default="", help="short tag added to the result file names")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    from backend.app.db import init_app_db
    init_app_db()

    cases, dataset = dataset_info()
    if args.only:
        cases = [c for c in cases if any(c["id"].startswith(o) or c["category"].startswith(o) for o in args.only)]
    specs = args.models or [f"{os.environ.get('LLM_PROVIDER', 'gemini')}:"
                            f"{os.environ.get('GEMINI_MODEL') if os.environ.get('LLM_PROVIDER', 'gemini') == 'gemini' else os.environ.get('OLLAMA_MODEL')}"]
    for spec in specs:
        run_model(spec, cases, dataset, args.sleep, args.label)


def summarize(results: list[dict]) -> dict:
    by_category = defaultdict(lambda: [0, 0])
    by_check = defaultdict(lambda: [0, 0])
    answered = [r for r in results if not r.get("unavailable")]
    for r in answered:
        by_category[r["category"]][0] += r["passed"]
        by_category[r["category"]][1] += 1
        for name, check in r["checks"].items():
            by_check[name][0] += check["ok"]
            by_check[name][1] += 1
    durations = sorted(r["duration_s"] or 0 for r in answered)
    pick = lambda q: durations[min(len(durations) - 1, int(q * len(durations)))] if durations else 0
    n = max(len(answered), 1)
    return {
        "cases": len(results),
        "answered": len(answered),
        "unavailable": len(results) - len(answered),
        "passed": sum(r["passed"] for r in answered),
        "by_category": {k: {"passed": v[0], "total": v[1]} for k, v in by_category.items()},
        "by_check": {k: {"passed": v[0], "total": v[1]} for k, v in by_check.items()},
        "avg_duration_s": round(sum(durations) / n, 1),
        "p50_duration_s": round(pick(0.5), 1),
        "p95_duration_s": round(pick(0.95), 1),
        "avg_tool_calls": round(sum(len(r["tool_calls"]) for r in answered) / n, 2),
        "avg_input_tokens": round(sum(r["usage"].get("input_tokens", 0) for r in answered) / n),
        "avg_output_tokens": round(sum(r["usage"].get("output_tokens", 0) for r in answered) / n),
        "total_input_tokens": sum(r["usage"].get("input_tokens", 0) for r in answered),
        "total_output_tokens": sum(r["usage"].get("output_tokens", 0) for r in answered),
        "models_used": dict(Counter(r["model_used"] for r in answered)),
        "errors": sum(1 for r in answered if r["error"]),
    }


def print_summary(s: dict, label: str):
    pct = lambda p, t: f"{p}/{t} ({p / t:.0%})" if t else "-"
    print(f"\n=== {label}: {pct(s['passed'], s['answered'])} answered cases passed, {s['unavailable']} unavailable ===")
    print("\nBy category:")
    for k, v in s["by_category"].items():
        print(f"  {k:<22} {pct(v['passed'], v['total'])}")
    print("\nBy check:")
    for k, v in s["by_check"].items():
        print(f"  {k:<22} {pct(v['passed'], v['total'])}")
    print(f"\nLatency avg {s['avg_duration_s']}s / p50 {s['p50_duration_s']}s / p95 {s['p95_duration_s']}s, avg tool calls {s['avg_tool_calls']}, "
          f"tokens in/out {s['total_input_tokens']:,}/{s['total_output_tokens']:,}, errors {s['errors']}")
    print(f"Models used: {s['models_used']}")


if __name__ == "__main__":
    main()
