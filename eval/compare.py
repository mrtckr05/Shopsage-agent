"""Build a comparison table from saved evaluation runs.

Usage (from the project root):
    .venv/Scripts/python eval/compare.py              # latest full run per model, current dataset
    .venv/Scripts/python eval/compare.py --all-datasets

Only full runs on the same dataset (same version and content hash as eval/cases.json)
are compared, so every model in the table answered exactly the same questions.
Writes eval/results/comparison.md and eval/results/comparison.html.
"""

import argparse
import hashlib
import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT / "eval" / "results"
CASES_PATH = ROOT / "eval" / "cases.json"

CHECK_LABELS = {
    "completed": "Finished without error",
    "tools_called": "Called the expected tools",
    "no_forbidden_tools": "No unwanted tools (e.g. cart)",
    "search_args": "Correct search filters",
    "product_constraints": "Recommendations meet constraints",
    "grounded_ids": "No invented product ids",
    "grounded_prices": "No invented prices",
    "reviews_for": "Read reviews of the right product",
    "details_for": "Fetched details of the right products",
    "details_count": "Compared enough products",
    "cart_add": "Added the right item to cart",
    "no_products": "Recommended nothing when it shouldn't",
    "answer_content": "Honest / on-topic answer",
}
CATEGORY_LABELS = {
    "structured_search": "Structured search",
    "negative_constraints": "Negative constraints",
    "review_rag": "Review RAG",
    "comparison": "Comparison",
    "cart": "Cart actions",
    "out_of_scope": "Out of scope / honesty",
    "clarification": "Clarification",
}


def load_runs(all_datasets: bool) -> tuple[list[dict], dict]:
    raw = CASES_PATH.read_bytes()
    current = {"version": json.loads(raw).get("version", "unversioned"), "sha256": hashlib.sha256(raw).hexdigest()[:12]}
    latest: dict[tuple, dict] = {}
    for path in sorted(RESULTS_DIR.glob("*.json")):
        run = json.loads(path.read_text(encoding="utf-8"))
        if run.get("partial", True) or "dataset" not in run:
            continue
        if not all_datasets and run["dataset"]["sha256"] != current["sha256"]:
            continue
        run["_file"] = path.name
        latest[(run["model"], run["dataset"]["sha256"])] = run  # files sort by time, so the last one wins
    runs = sorted(latest.values(), key=lambda r: (coverage(r) < MIN_COVERAGE,
                                                 -r["summary"]["passed"] / max(r["summary"]["answered"], 1), r["model"]))
    return runs, current


MIN_COVERAGE = 0.9  # models that answered fewer cases are listed last and flagged


class Rate(float):
    """A share between 0 and 1, shown as a percentage (plain numbers are shown as-is)."""


def rate(passed: int, total: int) -> Rate | None:
    return Rate(passed / total) if total else None


def coverage(run: dict) -> float:
    return run["summary"]["answered"] / max(run["summary"]["cases"], 1)


def build_rows(runs: list[dict]) -> tuple[list[str], list[tuple[str, list]]]:
    headers = [r["model"] + ("" if coverage(r) >= MIN_COVERAGE else " (incomplete)") for r in runs]
    s = [r["summary"] for r in runs]
    rows: list[tuple[str, list]] = []
    rows.append(("**Overall pass rate**", [rate(x["passed"], x["answered"]) for x in s]))
    rows.append(("Cases answered / unavailable", [f"{x['answered']} / {x['unavailable']}" for x in s]))
    categories = list(dict.fromkeys(c for x in s for c in x["by_category"]))
    for c in categories:
        rows.append((f"Category: {CATEGORY_LABELS.get(c, c)}",
                     [rate(x["by_category"].get(c, {}).get("passed", 0), x["by_category"].get(c, {}).get("total", 0)) for x in s]))
    checks = list(dict.fromkeys(k for x in s for k in x["by_check"]))
    for k in checks:
        rows.append((f"Check: {CHECK_LABELS.get(k, k)}",
                     [rate(x["by_check"].get(k, {}).get("passed", 0), x["by_check"].get(k, {}).get("total", 0)) for x in s]))
    rows.append(("Latency avg / p50 / p95 (s)", [f"{x['avg_duration_s']} / {x['p50_duration_s']} / {x['p95_duration_s']}" for x in s]))
    rows.append(("Avg tool calls per case", [x["avg_tool_calls"] for x in s]))
    rows.append(("Avg tokens in / out per case", [f"{x['avg_input_tokens']:,} / {x['avg_output_tokens']:,}" for x in s]))
    return headers, rows


def fmt(value) -> str:
    if value is None:
        return "–"
    if isinstance(value, Rate):
        return f"{value:.0%}"
    return str(value)


def to_markdown(runs: list[dict], current: dict) -> str:
    headers, rows = build_rows(runs)
    lines = [f"# Assistant model comparison", "",
             f"Dataset {current['version']} ({current['sha256']}), {runs[0]['dataset']['cases']} cases. "
             f"Same prompt, tools, temperature {runs[0]['settings']['temperature']}, seed {runs[0]['settings']['seed']}, no model fallback.",
             f"Models marked (incomplete) answered fewer than {MIN_COVERAGE:.0%} of the cases (free-tier quota or overload); "
             "their pass rates cover only the cases they answered and are not comparable.", "",
             "| Metric | " + " | ".join(headers) + " |", "|---|" + "---|" * len(headers)]
    for label, values in rows:
        lines.append(f"| {label} | " + " | ".join(fmt(v) for v in values) + " |")
    lines += ["", "Failures per model:", ""]
    for run in runs:
        failed = [r for r in run["results"] if not r["passed"] and not r.get("unavailable")]
        lines.append(f"- **{run['model']}**: " + (", ".join(
            f"{r['id']} ({', '.join(k for k, c in r['checks'].items() if not c['ok'])})" for r in failed) or "none"))
    return "\n".join(lines) + "\n"


def to_html(runs: list[dict], current: dict) -> str:
    headers, rows = build_rows(runs)

    def cell(v) -> str:
        if isinstance(v, Rate):
            hue = int(v * 120)  # red -> green
            return f'<td class="num" style="background:hsl({hue} 70% 50% / 0.22)">{v:.0%}</td>'
        return f'<td class="num">{html.escape(fmt(v))}</td>'

    body = "".join(
        f"<tr{' class=\"group\"' if label.startswith('**') else ''}><th>{html.escape(label.strip('*'))}</th>{''.join(cell(v) for v in values)}</tr>"
        for label, values in rows
    )
    case_ids = [r["id"] for r in runs[0]["results"]]
    grid = "".join(
        "<tr><th>" + html.escape(cid) + "</th>" + "".join(
            (lambda r: '<td class="na">n/a</td>' if r.get("unavailable") else
             ('<td class="ok">✓</td>' if r["passed"] else
              f'<td class="bad" title="{html.escape("; ".join(f"{k}: {c["reason"]}" for k, c in r["checks"].items() if not c["ok"]))}">✗</td>'))
            (next(x for x in run["results"] if x["id"] == cid))
            for run in runs) + "</tr>"
        for cid in case_ids
    )
    head = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Model comparison</title><style>
body{{font:14px/1.45 system-ui,sans-serif;margin:24px;color:#1a1d23;background:#f5f6f8}}
h1{{font-size:20px}} p{{color:#555}} table{{border-collapse:collapse;background:#fff;margin:16px 0;font-size:13px}}
th,td{{border:1px solid #e2e5ea;padding:6px 10px;text-align:left}} thead th{{background:#eef1f6;position:sticky;top:0}}
td.num{{text-align:right;font-variant-numeric:tabular-nums}} tr.group th,tr.group td{{font-weight:700}}
td.ok{{color:#1a7f37;text-align:center}} td.bad{{color:#c62828;text-align:center;cursor:help}} td.na{{color:#999;text-align:center}}
</style></head><body>
<h1>Assistant model comparison</h1>
<p>Dataset {current['version']} ({current['sha256']}), {runs[0]['dataset']['cases']} cases. Same prompt, tools, temperature and seed; no fallback to another model.
Models marked (incomplete) answered fewer than {MIN_COVERAGE:.0%} of the cases; their rates cover only those cases and are not comparable.</p>
<table><thead><tr><th>Metric</th>{head}</tr></thead><tbody>{body}</tbody></table>
<h2>Per case</h2><p>Hover a ✗ to see why it failed.</p>
<table><thead><tr><th>Case</th>{head}</tr></thead><tbody>{grid}</tbody></table>
</body></html>"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--all-datasets", action="store_true", help="include runs on older versions of the test set")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    runs, current = load_runs(args.all_datasets)
    if not runs:
        raise SystemExit("No full runs on the current dataset yet. Run eval/run_eval.py without --only first.")
    md = to_markdown(runs, current)
    (RESULTS_DIR / "comparison.md").write_text(md, encoding="utf-8")
    (RESULTS_DIR / "comparison.html").write_text(to_html(runs, current), encoding="utf-8")
    print(md)
    print("Saved eval/results/comparison.md and eval/results/comparison.html")


if __name__ == "__main__":
    main()
