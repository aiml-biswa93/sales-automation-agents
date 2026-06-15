"""
LLM Factory — auto-selects the best available LLM backend.

Priority (checked in order):
  1. OpenAI    — if OPENAI_API_KEY is set → GPT-4o / GPT-4o-mini
  2. Ollama    — if Ollama is reachable   → local open-source model (free)
  3. None      → caller falls back to rule-based / template dev mode

Why Ollama?
  Ollama runs LLMs entirely on your machine (CPU or GPU).
  No API key. No monthly bill. No data leaves your laptop.
  Models: Llama 3.1, Mistral, Gemma 2, Qwen 2.5, Phi-3 — all free.

Environment variables:
  OPENAI_API_KEY   → enables OpenAI (paid, best quality)
  OLLAMA_BASE_URL  → Ollama URL (default: http://localhost:11434)
                     In Docker:  http://ollama:11434
  OLLAMA_MODEL     → model to pull/use (default: llama3.1)
                     Recommended options:
                       llama3.1        — best all-round (4.7 GB)
                       mistral         — fast, great at JSON (4.1 GB)
                       qwen2.5         — excellent instruction following (4.4 GB)
                       phi3:mini       — smallest, fastest (2.3 GB)
                       gemma2:9b       — Google's open model (5.5 GB)

Usage:
    from agents.llm import get_llm, get_llm_mode

    llm = get_llm()           # best available
    if llm is None:
        # fall back to templates / rule-based
        ...

    # For structured JSON output (scorer, parsers):
    llm = get_llm(json_mode=True)

    # Log which backend is active:
    mode = get_llm_mode()   # "openai" | "ollama" | "dev"
"""

import os
import httpx

# ── Config ────────────────────────────────────────────────────────────────────

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL    = os.getenv("OLLAMA_MODEL",    "llama3.1")

# Temperature presets
_TEMP_PRECISE  = 0.0   # scorer — deterministic JSON
_TEMP_CREATIVE = 0.7   # outreach copy — varied, human-sounding


def _openai_key() -> str:
    return os.getenv("OPENAI_API_KEY", "").strip()


def _ollama_reachable() -> bool:
    """Quick TCP probe — returns True if Ollama is listening."""
    try:
        r = httpx.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=2.0)
        return r.status_code == 200
    except Exception:
        return False


# ── Public API ────────────────────────────────────────────────────────────────

def get_llm_mode() -> str:
    """
    Return which LLM backend will be used.
    Useful for logging and test assertions.

    Returns: "openai" | "ollama" | "dev"
    """
    if _openai_key():
        return "openai"
    if _ollama_reachable():
        return "ollama"
    return "dev"


def get_llm(temperature: float | None = None, json_mode: bool = False):
    """
    Return the best available LangChain chat model, or None (dev mode).

    Args:
        temperature: Override default temperature.
                     None → use preset for the selected backend.
        json_mode:   Request structured JSON output.
                     For Ollama: sets format="json" on the model.
                     For OpenAI: caller should use JsonOutputParser.

    Returns:
        A LangChain BaseChatModel, or None if no LLM is available.
    """
    # ── 1. OpenAI ─────────────────────────────────────────────────────────────
    if _openai_key():
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model="gpt-4o-mini",
            temperature=temperature if temperature is not None else _TEMP_PRECISE,
        )

    # ── 2. Ollama ─────────────────────────────────────────────────────────────
    if _ollama_reachable():
        from langchain_ollama import ChatOllama
        kwargs: dict = {
            "model":    OLLAMA_MODEL,
            "base_url": OLLAMA_BASE_URL,
            "temperature": temperature if temperature is not None else _TEMP_PRECISE,
        }
        if json_mode:
            kwargs["format"] = "json"
        return ChatOllama(**kwargs)

    # ── 3. Dev mode ───────────────────────────────────────────────────────────
    return None


def get_creative_llm():
    """
    Return an LLM tuned for creative writing (outreach copy, DMs).
    Higher temperature for more human-sounding output.
    """
    if _openai_key():
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model="gpt-4o", temperature=_TEMP_CREATIVE)

    if _ollama_reachable():
        from langchain_ollama import ChatOllama
        return ChatOllama(
            model=OLLAMA_MODEL,
            base_url=OLLAMA_BASE_URL,
            temperature=_TEMP_CREATIVE,
        )

    return None


def llm_backend_info() -> dict:
    """Return a dict describing the active backend — useful for /health endpoint."""
    mode = get_llm_mode()
    if mode == "openai":
        return {"llm_backend": "openai", "model": "gpt-4o-mini / gpt-4o", "cost": "paid"}
    if mode == "ollama":
        return {"llm_backend": "ollama", "model": OLLAMA_MODEL, "cost": "free", "url": OLLAMA_BASE_URL}
    return {"llm_backend": "dev", "model": "rule-based + templates", "cost": "free"}
