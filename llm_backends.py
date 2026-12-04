"""Provider-agnostic tool-calling loop.

Two implementations of the same loop:
  * AnthropicBackend  - Claude via the official `anthropic` SDK (default when ANTHROPIC_API_KEY is set)
  * OpenAICompatBackend - any OpenAI-compatible chat endpoint: OpenAI, Groq, Gemini, OpenRouter, or a
    local Ollama server (used for offline development on the M1).

Selection (first match wins): LLM_PROVIDER env var, else whichever API key is present, else a
reachable local Ollama, else None (run.py then uses the deterministic rule-based fallback).
LLM_MODEL overrides the model name; LLM_BASE_URL overrides the endpoint.
"""
import json
import os
import re
import sys
import time
import urllib.request

MAX_STEPS = 8  # max model turns per query (bounds cost and runaway tool loops)

_OPENAI_COMPAT = {
    # provider: (api-key env vars, base_url, default model)
    "openai": (["OPENAI_API_KEY"], None, "gpt-4.1-mini"),
    "groq": (["GROQ_API_KEY"], "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    "gemini": (["GEMINI_API_KEY", "GOOGLE_API_KEY"], "https://generativelanguage.googleapis.com/v1beta/openai/", "gemini-3.5-flash-lite"),
    "openrouter": (["OPENROUTER_API_KEY"], "https://openrouter.ai/api/v1", "openai/gpt-4.1-mini"),
    "ollama": ([], None, "qwen2.5:7b"),
}
# Tried in order when the current model's daily quota is used up. Gemini free-tier quotas are per model,
# so lighter models usually still have quota. Override with LLM_FALLBACK_MODELS="m1,m2".
_FALLBACK_CHAIN = {
    "gemini": ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-lite-latest",  # 500 req/day free
               "gemini-flash-latest", "gemini-3.5-flash"],  # 20 req/day free
}
_CLAUDE_FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1"}


def _model_exhausted(e):
    """True if retrying the same model is pointless: a daily quota is used up (Gemini free tier: 20 requests
    per model per day, 'retry in 2h19m') or the model is retired (404). The caller then switches model."""
    code = getattr(e, "status_code", None)
    text = str(getattr(e, "body", "")) + str(e)
    if code == 404:
        return True
    return code == 429 and bool(re.search(r"per ?day|PerDay|retry in \d+h", text, re.I))


def _call_with_backoff(fn, attempts=6, max_wait=65):
    """Retry rate-limit (429) and overload (503/529) errors, waiting as long as the provider asks.
    Free tiers (e.g. Gemini) ask for 10-60 s, longer than the SDKs' own short exponential backoff.
    Daily-quota / retired-model errors are raised at once so the backend can switch to a fallback model."""
    for i in range(attempts):
        try:
            return fn()
        except Exception as e:
            code = getattr(e, "status_code", None)
            if code not in (429, 500, 503, 529) or i == attempts - 1 or _model_exhausted(e):
                raise
            wait = None
            resp = getattr(e, "response", None)
            if resp is not None and resp.headers.get("retry-after"):
                try:
                    wait = float(resp.headers["retry-after"])
                except ValueError:
                    pass
            if wait is None:  # Gemini puts it in the body: "retryDelay": "37s" / "retry in 37.2s"
                m = re.search(r"retry(?:Delay\W+|\s+in\s+)(\d+(?:\.\d+)?)s", str(getattr(e, "body", "")) + str(e))
                wait = float(m.group(1)) if m else min(5 * 2 ** i, max_wait)
            wait = min(wait + 1, max_wait)
            print(f"[rate-limit] HTTP {code}; waiting {wait:.0f}s (attempt {i + 1}/{attempts})", file=sys.stderr)
            time.sleep(wait)


def _dump(obj):
    return json.dumps(obj, ensure_ascii=False, default=str)


class AnthropicBackend:
    name = "anthropic"

    def __init__(self, model=None):
        import anthropic
        self.client = anthropic.Anthropic(max_retries=2)
        self.model = model or "claude-opus-5-5"
        self.effort = os.getenv("LLM_EFFORT", "medium")

    def run(self, system, user_text, tool_specs, session):
        tools = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tool_specs]
        messages = [{"role": "user", "content": user_text}]
        extra = {}
        if self.model in _CLAUDE_FALLBACK_MODELS:
            # server-side refusal fallback: if a safety classifier declines, the API re-runs on a fallback model
            extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        for _ in range(MAX_STEPS):
            kw = {"tools": tools} if tools else {}
            resp = _call_with_backoff(lambda: self.client.beta.messages.create(
                model=self.model, max_tokens=8000, system=system, messages=messages,
                output_config={"effort": self.effort}, **kw, **extra))
            if resp.stop_reason == "refusal":
                return None
            messages.append({"role": "assistant", "content": resp.content})  # keep thinking blocks intact
            if resp.stop_reason == "pause_turn":
                continue
            uses = [b for b in resp.content if b.type == "tool_use"]
            if not uses:
                return "".join(b.text for b in resp.content if b.type == "text")
            results = []
            for u in uses:
                out = session.run(u.name, u.input)
                results.append({"type": "tool_result", "tool_use_id": u.id, "content": _dump(out),
                                **({"is_error": True} if isinstance(out, dict) and "error" in out else {})})
            messages.append({"role": "user", "content": results})
        return None


class OpenAICompatBackend:
    def __init__(self, provider, model=None, base_url=None, api_key=None):
        from openai import OpenAI
        self.name = provider
        keys, default_base, default_model = _OPENAI_COMPAT[provider]
        if provider == "ollama":
            default_base = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/") + "/v1"
            api_key = "ollama"
        self.client = OpenAI(api_key=api_key, base_url=base_url or default_base, max_retries=1, timeout=300)
        self.model = model or default_model
        fb = os.getenv("LLM_FALLBACK_MODELS")
        self.fallbacks = [m.strip() for m in fb.split(",") if m.strip()] if fb else \
            [m for m in _FALLBACK_CHAIN.get(provider, []) if m != self.model]

    def run(self, system, user_text, tool_specs, session):
        """Run the tool loop; if the model's daily quota is exhausted (or it is retired), switch to the next
        model in the fallback chain and restart this query. The switch is sticky for the rest of the run.
        Side-effecting tools are de-duplicated by ToolSession, so a restart never repeats an action."""
        while True:
            try:
                return self._run(system, user_text, tool_specs, session)
            except Exception as e:
                if not (_model_exhausted(e) and self.fallbacks):
                    raise
                old, self.model = self.model, self.fallbacks.pop(0)
                print(f"[model-fallback] {old} unavailable (HTTP {getattr(e, 'status_code', '?')}: daily quota or "
                      f"retired); switching to {self.model}", file=sys.stderr)

    def _run(self, system, user_text, tool_specs, session):
        tools = [{"type": "function", "function": t} for t in tool_specs]
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user_text}]
        nudged = False
        for _ in range(MAX_STEPS):
            kw = {"tools": tools} if tools else {}
            resp = _call_with_backoff(lambda: self.client.chat.completions.create(
                model=self.model, messages=messages, temperature=0, **kw))
            msg = resp.choices[0].message
            if msg.tool_calls:
                # echo the provider's message back unchanged: keeps provider extras such as Gemini 3's
                # thought signatures (extra_content), which multi-turn tool calling requires
                am = msg.model_dump(exclude_none=True)
                am["content"] = am.get("content") or ""
                messages.append(am)
                for c in msg.tool_calls:
                    try:
                        args = json.loads(c.function.arguments or "{}")
                    except json.JSONDecodeError:
                        args = None
                    out = session.run(c.function.name, args) if isinstance(args, dict) else \
                        {"error": "Arguments were not valid JSON; call the tool again."}
                    messages.append({"role": "tool", "tool_call_id": c.id, "content": _dump(out)})
                continue
            if (msg.content or "").strip():
                return msg.content
            if nudged:  # small local models sometimes return an empty turn
                return None
            nudged = True
            messages.append({"role": "user", "content": "Continue. Reply now with the final JSON object only."})
        return None


def _ollama_up():
    url = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/") + "/api/tags"
    try:
        with urllib.request.urlopen(url, timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False


def make_backend():
    provider = os.getenv("LLM_PROVIDER", "").strip().lower()
    model = os.getenv("LLM_MODEL") or None
    base_url = os.getenv("LLM_BASE_URL") or None
    if provider == "rules":
        return None
    if provider in ("anthropic", "claude") or (not provider and os.getenv("ANTHROPIC_API_KEY")):
        return AnthropicBackend(model)
    candidates = [provider] if provider else ["openai", "groq", "gemini", "openrouter"]
    for p in candidates:
        if p not in _OPENAI_COMPAT:
            raise ValueError(f"Unknown LLM_PROVIDER '{p}'")
        keys = _OPENAI_COMPAT[p][0]
        key = next((os.getenv(k) for k in keys if os.getenv(k)), None)
        if p == "ollama" or key:
            return OpenAICompatBackend(p, model, base_url, key)
    if not provider and _ollama_up():
        return OpenAICompatBackend("ollama", model, base_url)
    return None
