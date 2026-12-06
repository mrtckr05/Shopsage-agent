"""Talk to the assistant from the terminal, without the web UI.

Usage (from the project root):
    .venv/Scripts/python scripts/chat_cli.py "wireless earbuds under $50"
    .venv/Scripts/python scripts/chat_cli.py            # interactive

Uses the same settings as the server (.env): LLM_PROVIDER, model, API key.
Set LLM_PROVIDER=ollama in the environment to try the local model.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.app.assistant.agent import run_agent  # noqa: E402
from backend.app.assistant.providers import HistoryMessage  # noqa: E402
from backend.app.db import init_app_db, open_app_db, open_store  # noqa: E402


def ask(history: list[HistoryMessage], message: str) -> str:
    store, app_db = open_store(), open_app_db()
    answer = ""
    try:
        for event in run_agent(store, app_db, "cli-session", history, message):
            if event["type"] == "tool_call":
                print(f"  -> {event['name']}({event['args']})")
            elif event["type"] == "tool_result":
                print(f"     {event['summary']}")
            elif event["type"] == "message":
                answer = event["text"]
                print(f"\n{answer}\n")
                for p in event["products"]:
                    print(f"  [{p['id']}] ${p['price']}  {p['title'][:80]}")
            elif event["type"] == "error":
                print(f"\nERROR: {event['message']}")
    finally:
        store.close()
        app_db.close()
    return answer


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    init_app_db()
    history: list[HistoryMessage] = []
    if len(sys.argv) > 1:
        ask(history, " ".join(sys.argv[1:]))
        return
    while True:
        try:
            message = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not message:
            continue
        answer = ask(history, message)
        history += [HistoryMessage("user", message), HistoryMessage("assistant", answer)]


if __name__ == "__main__":
    main()
