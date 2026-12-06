"""Re-apply the current checks to saved runs without calling any model again.

Use it after fixing or tightening a check in run_eval.py, so earlier runs stay
comparable with new ones.

    .venv/Scripts/python eval/rescore.py                 # every full run on the current dataset
    .venv/Scripts/python eval/rescore.py eval/results/<file>.json

Each result normally carries its full trace. Runs saved before that was added are
matched to their traces in data/traces/ (same model, same message, source "eval").
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))

from run_eval import CASES_PATH, RESULTS_DIR, dataset_info, evaluate, print_summary, summarize  # noqa: E402
from backend.app.db import open_store  # noqa: E402

TRACE_DIR = ROOT / "data" / "traces"


def eval_traces() -> list[dict]:
    traces = []
    for path in sorted(TRACE_DIR.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            t = json.loads(line)
            if t.get("source") == "eval":
                traces.append(t)
    return traces


def find_trace(traces: list[dict], model: str, message: str, before: datetime) -> dict | None:
    """Latest eval trace for this model and message that started before the run was saved."""
    matches = [t for t in traces if t["model"] == model and t["message"] == message
               and datetime.fromisoformat(t["time"]) <= before]
    return matches[-1] if matches else None


def rescore(path: Path, cases: dict[str, dict], traces: list[dict], store) -> None:
    run = json.loads(path.read_text(encoding="utf-8"))
    saved_at = datetime.fromisoformat(run["time"]).astimezone(timezone.utc)  # run time is local, traces are UTC
    missing = 0
    for r in run["results"]:
        if r.get("unavailable"):
            continue
        trace = r.get("trace") or find_trace(traces, run["model"], r["message"], saved_at)
        if trace is None:
            missing += 1
            continue
        r["trace"] = trace
        checks = evaluate(store, cases[r["id"]], trace, r["answer"], r["cited"])
        r["checks"] = {k: {"ok": ok, "reason": why} for k, (ok, why) in checks.items()}
        r["passed"] = all(ok for ok, _ in checks.values())
    run["summary"] = summarize(run["results"])
    run["rescored_at"] = datetime.now().isoformat()
    path.write_text(json.dumps(run, indent=1, ensure_ascii=False), encoding="utf-8")
    print_summary(run["summary"], run["model"])
    if missing:
        print(f"  ({missing} case(s) kept their old score: no trace found)")
    print(f"Rescored {path.resolve().relative_to(ROOT)}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    case_list, dataset = dataset_info()
    cases = {c["id"]: c for c in case_list}
    if len(sys.argv) > 1:
        paths = [Path(p) for p in sys.argv[1:]]
    else:
        paths = []
        for p in sorted(RESULTS_DIR.glob("*.json")):
            if p.name.startswith("comparison"):
                continue
            run = json.loads(p.read_text(encoding="utf-8"))
            if not run.get("partial", True) and run.get("dataset", {}).get("sha256") == dataset["sha256"]:
                paths.append(p)
    traces = eval_traces()
    store = open_store()
    for path in paths:
        rescore(path, cases, traces, store)


if __name__ == "__main__":
    main()
