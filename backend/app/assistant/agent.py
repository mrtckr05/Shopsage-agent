"""The agent loop.

One user message -> up to `max_steps` model calls. Each call either answers in
text (done) or asks for tools, which are run and returned to the model. Progress
is yielded as events so the UI can show what the assistant is doing, and every
run is written to data/traces/ for later evaluation.
"""

import json
import re
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Iterator

from .. import catalog
from ..db import ROOT
from .config import get_settings
from .prompts import build_system_prompt
from .providers import HistoryMessage, ProviderError, ToolSpec, model_label, start_conversation
from .tools import TOOLS, TOOLS_BY_NAME, ToolContext, to_json

TRACE_DIR = ROOT / "data" / "traces"
PRODUCT_MARKER = re.compile(r"\[\[product:([A-Za-z0-9]+)\]\]")
MAX_HISTORY_MESSAGES = 20
MAX_TOOL_OUTPUT_CHARS = 12000


def _tool_summary(name: str, output: dict[str, Any]) -> str:
    """Short human-readable note about a tool result, shown in the chat UI."""
    if "error" in output:
        return f"Error: {output['error']}"
    if name == "search_products":
        return f"{len(output['products'])} shown of {output['total_matching']:,} matching"
    if name == "get_product_details":
        return f"{len(output['products'])} product(s)"
    if name == "search_reviews":
        return f"{len(output['reviews'])} review excerpt(s)"
    if name in ("add_to_cart", "view_cart"):
        cart = output.get("cart", output)
        return f"{len(cart['items'])} item(s) in cart, ${cart['total_usd']:.2f}"
    return "done"


def run_agent(
    store: sqlite3.Connection,
    app_db: sqlite3.Connection,
    session_id: str,
    history: list[HistoryMessage],
    message: str,
    source: str = "web",
    on_trace: Callable[[dict[str, Any]], None] | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield events: tool_call, tool_result, message, error.

    `source` is recorded in the trace ("web", "cli", "eval"); `on_trace` receives the
    finished trace, which is how the evaluation reads tool arguments and outputs.
    """
    settings = get_settings()
    started = time.time()
    trace: dict[str, Any] = {
        "id": uuid.uuid4().hex,
        "time": datetime.now(timezone.utc).isoformat(),
        "model": model_label(settings),
        "source": source,
        "session_id": session_id,
        "history_length": len(history),
        "message": message,
        "steps": [],
    }
    ctx = ToolContext(store=store, app_db=app_db, session_id=session_id)
    # Products the model may legitimately cite: anything it saw this run or cited in earlier turns.
    for past in history:
        if past.role == "assistant":
            ctx.seen_products.update(PRODUCT_MARKER.findall(past.text))

    try:
        conversation = start_conversation(
            settings,
            system=build_system_prompt(store),
            tools=[ToolSpec(t.name, t.description, t.json_schema()) for t in TOOLS],
            history=history[-MAX_HISTORY_MESSAGES:] + [HistoryMessage("user", message)],
        )
        final_text = None
        for _ in range(settings.max_steps):
            turn = conversation.step()
            step: dict[str, Any] = {"text": turn.text, "usage": turn.usage, "tool_calls": []}
            trace["steps"].append(step)
            if not turn.tool_calls:
                final_text = turn.text
                break

            results = []
            for call in turn.tool_calls:
                yield {"type": "tool_call", "name": call.name, "args": call.args}
                tool = TOOLS_BY_NAME.get(call.name)
                if tool is None:
                    output = {"error": f"Unknown tool '{call.name}'."}
                else:
                    try:
                        output = tool.run(ctx, call.args)
                    except Exception as e:  # a tool bug should not kill the conversation
                        output = {"error": f"Tool failed: {type(e).__name__}"}
                text = to_json(output)
                if len(text) > MAX_TOOL_OUTPUT_CHARS:
                    text = to_json({"error": "Result too large. Ask for fewer items."})
                results.append((call, text))
                summary = _tool_summary(call.name, output)
                step["tool_calls"].append({"name": call.name, "args": call.args, "summary": summary, "output": output})
                yield {"type": "tool_result", "name": call.name, "summary": summary}
            conversation.add_tool_results(results)

        actual_model = getattr(conversation, "model", None)
        if actual_model:
            trace["model_used"] = actual_model
        if final_text is None:
            final_text = "Sorry, I could not finish that request. Could you rephrase or narrow it down?"
            trace["stopped"] = "max_steps"

        text, products, unverified = _resolve_products(store, final_text, ctx.seen_products)
        trace["answer"] = text
        trace["cited_products"] = [p["id"] for p in products]
        trace["unverified_citations"] = unverified
        yield {"type": "message", "text": text, "products": products}

    except ProviderError as e:
        trace["error"] = str(e)
        yield {"type": "error", "message": str(e)}
    except Exception as e:
        trace["error"] = f"{type(e).__name__}: {e}"
        yield {"type": "error", "message": "Something went wrong in the assistant. Please try again."}
        raise
    finally:
        trace["duration_s"] = round(time.time() - started, 2)
        trace["usage"] = {
            key: sum(s["usage"].get(key, 0) for s in trace["steps"]) for key in ("input_tokens", "output_tokens")
        }
        _write_trace(trace)
        if on_trace:
            on_trace(trace)


def _resolve_products(store: sqlite3.Connection, text: str, seen: set[str]) -> tuple[str, list[dict], list[str]]:
    """Keep markers for products the model actually saw; drop the rest (likely hallucinated ids)."""
    cited = list(dict.fromkeys(PRODUCT_MARKER.findall(text)))
    valid = [pid for pid in cited if pid in seen]
    unverified = [pid for pid in cited if pid not in seen]
    summaries = catalog.get_summaries(store, valid)

    def replace(match: re.Match) -> str:
        return match.group(0) if match.group(1) in summaries else ""

    text = PRODUCT_MARKER.sub(replace, text)
    if unverified:
        text = re.sub(r"\*\*\s*\*\*", "", text)  # bold markers left empty by a removed citation
    products = [summaries[pid].model_dump() for pid in valid if pid in summaries]
    return text, products, unverified


def _write_trace(trace: dict[str, Any]) -> None:
    try:
        TRACE_DIR.mkdir(parents=True, exist_ok=True)
        path = TRACE_DIR / f"{datetime.now(timezone.utc):%Y-%m-%d}.jsonl"
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(trace, ensure_ascii=False, default=str) + "\n")
    except OSError:
        pass
