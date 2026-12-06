"""LLM providers behind one small interface.

The agent loop talks to a `Conversation`: it calls `step()` to get the model's next
turn (text and/or tool calls), runs the tools, hands results back with
`add_tool_results()`, and repeats. Each provider keeps its own native message
history, so provider-specific details (Gemini thought signatures, Ollama message
format) never leak into the agent.
"""

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from .config import Settings


class ProviderError(Exception):
    """A model call failed in a way the user should hear about (quota, bad key, model offline)."""


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass
class Turn:
    text: str
    tool_calls: list[ToolCall]
    usage: dict[str, int] = field(default_factory=dict)


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON schema


@dataclass
class HistoryMessage:
    role: str  # "user" or "assistant"
    text: str


class Conversation(Protocol):
    def step(self) -> Turn: ...
    def add_tool_results(self, results: list[tuple[ToolCall, str]]) -> None: ...


# ---------------------------------------------------------------- Gemini


class GeminiConversation:
    def __init__(self, settings: Settings, system: str, tools: list[ToolSpec], history: list[HistoryMessage]):
        from google import genai
        from google.genai import types

        if not settings.gemini_api_key:
            raise ProviderError("GEMINI_API_KEY is not set. Add it to the .env file in the project root.")
        self.types = types
        # Primary model first, then fallbacks used when a model is overloaded.
        self.models = [settings.gemini_model] + [m for m in settings.gemini_fallback_models if m != settings.gemini_model]
        self.model = self.models[0]
        self.client = genai.Client(
            api_key=settings.gemini_api_key,
            # Fail fast and let this class decide about retries; the SDK's own retries
            # can otherwise keep a request hanging for minutes.
            http_options=types.HttpOptions(timeout=90_000, retry_options=types.HttpRetryOptions(attempts=1)),
        )
        self.config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=settings.temperature,
            seed=settings.seed,
            tools=[types.Tool(function_declarations=[
                types.FunctionDeclaration(name=t.name, description=t.description, parameters_json_schema=t.parameters)
                for t in tools
            ])],
            # We run the tool loop ourselves so every call can be logged, validated and limited.
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        self.contents = [
            types.Content(role="user" if m.role == "user" else "model", parts=[types.Part(text=m.text)])
            for m in history
        ]

    def step(self) -> Turn:
        from google.genai import errors

        try:
            response = self._generate_with_retry()
        except errors.APIError as e:
            if e.code == 429:
                raise ProviderError("Gemini rate limit reached. Wait a minute and try again.") from e
            if e.code in (400, 401, 403) and "API key" in str(e):
                raise ProviderError("Gemini rejected the API key. Check GEMINI_API_KEY in .env.") from e
            if e.code in (500, 502, 503, 504):
                raise ProviderError("Gemini is overloaded right now. Try again in a moment, "
                                    "or set GEMINI_MODEL to another model in .env.") from e
            if e.code == 404:
                raise ProviderError(f"Gemini model '{self.model}' was not found. Check GEMINI_MODEL in .env.") from e
            raise ProviderError(f"Gemini error {e.code}: {e.message}") from e

        candidate = response.candidates[0] if response.candidates else None
        if candidate is None or candidate.content is None:
            reason = getattr(candidate, "finish_reason", None) or "no candidates"
            raise ProviderError(f"Gemini returned no answer ({reason}).")

        # Keep the model's content exactly as returned: it carries thought signatures
        # that must be sent back with the tool results.
        self.contents.append(candidate.content)
        parts = candidate.content.parts or []
        text = "".join(p.text for p in parts if p.text and not p.thought)
        calls = [
            ToolCall(id=p.function_call.id or uuid.uuid4().hex[:8], name=p.function_call.name,
                     args=dict(p.function_call.args or {}))
            for p in parts if p.function_call
        ]
        meta = response.usage_metadata
        usage = {
            "input_tokens": getattr(meta, "prompt_token_count", 0) or 0,
            "output_tokens": (getattr(meta, "candidates_token_count", 0) or 0)
            + (getattr(meta, "thoughts_token_count", 0) or 0),
        }
        return Turn(text=text, tool_calls=calls, usage=usage)

    def _generate_with_retry(self):
        """Retry once on temporary server errors, then move on to the next fallback model."""
        from google.genai import errors

        last_error = None
        for model in self.models[self.models.index(self.model):]:
            for attempt in range(2):
                try:
                    response = self.client.models.generate_content(model=model, contents=self.contents, config=self.config)
                    self.model = model
                    return response
                except errors.APIError as e:
                    if e.code not in (500, 502, 503, 504):
                        raise
                    last_error = e
                    if attempt == 0:
                        time.sleep(1.5)
        raise last_error

    def add_tool_results(self, results: list[tuple[ToolCall, str]]) -> None:
        types = self.types
        self.contents.append(types.Content(role="user", parts=[
            types.Part(function_response=types.FunctionResponse(
                id=call.id, name=call.name, response={"result": json.loads(output)},
            ))
            for call, output in results
        ]))


# ---------------------------------------------------------------- Ollama


class OllamaConversation:
    def __init__(self, settings: Settings, system: str, tools: list[ToolSpec], history: list[HistoryMessage]):
        self.url = f"{settings.ollama_url}/api/chat"
        self.model = settings.ollama_model
        self.think = settings.ollama_think
        self.options = {"temperature": settings.temperature, "num_ctx": 16384}
        if settings.seed is not None:
            self.options["seed"] = settings.seed
        self.tools = [
            {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
            for t in tools
        ]
        self.messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        self.messages += [{"role": m.role, "content": m.text} for m in history]

    def step(self) -> Turn:
        body = {"model": self.model, "messages": self.messages, "tools": self.tools,
                "stream": False, "think": self.think, "options": self.options}
        try:
            response = httpx.post(self.url, json=body, timeout=300)
        except httpx.HTTPError as e:
            raise ProviderError(f"Could not reach Ollama at {self.url}. Is it running?") from e
        if response.status_code != 200:
            raise ProviderError(f"Ollama error {response.status_code}: {response.text[:200]}")
        data = response.json()
        message = data["message"]
        self.messages.append({k: v for k, v in message.items() if k in ("role", "content", "tool_calls")})
        calls = []
        for raw in message.get("tool_calls") or []:
            fn = raw["function"]
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            calls.append(ToolCall(id=uuid.uuid4().hex[:8], name=fn["name"], args=args))
        usage = {"input_tokens": data.get("prompt_eval_count", 0), "output_tokens": data.get("eval_count", 0)}
        return Turn(text=message.get("content") or "", tool_calls=calls, usage=usage)

    def add_tool_results(self, results: list[tuple[ToolCall, str]]) -> None:
        for call, output in results:
            self.messages.append({"role": "tool", "tool_name": call.name, "content": output})


def start_conversation(settings: Settings, system: str, tools: list[ToolSpec],
                       history: list[HistoryMessage]) -> Conversation:
    if settings.provider == "gemini":
        return GeminiConversation(settings, system, tools, history)
    if settings.provider == "ollama":
        return OllamaConversation(settings, system, tools, history)
    raise ProviderError(f"Unknown LLM_PROVIDER '{settings.provider}'. Use 'gemini' or 'ollama'.")


def model_label(settings: Settings) -> str:
    model = settings.gemini_model if settings.provider == "gemini" else settings.ollama_model
    return f"{settings.provider}:{model}"
