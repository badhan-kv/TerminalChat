"""Gemini chat completion calls, via Google's OpenAI-compatible endpoint."""

import random
import re
import time
from datetime import datetime

import httpx
from openai import APIStatusError, OpenAI

import search

BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

DEFAULT_MODEL = "gemini-3.5-flash-lite"
# Thinking tokens count against max_tokens and Gemini 3+ cannot turn thinking
# off, so keep it low and leave some headroom for it.
DEFAULT_MAX_TOKENS = 2048
REASONING_EFFORT = "low"
DEFAULT_TIMEOUT_MS = 60_000

RETRYABLE_STATUS = {429, 500, 502, 503, 504}
MAX_RETRIES = 4
MAX_BACKOFF_SECONDS = 30

# A 429 for a per-day quota, or for a model with a quota of 0, won't recover
# within a retry loop, so fail fast and tell the user to switch models.
_EXHAUSTED_QUOTA_RE = re.compile(r"PerDay|\blimit: 0\b")
# Google puts the suggested wait in the error body, e.g. 'retryDelay': '37s'.
_RETRY_DELAY_RE = re.compile(r"retryDelay\W+(\d+(?:\.\d+)?)s")

QUOTA_EXHAUSTED_HINT = (
    "Gemini's free-tier quota for model '{model}' is used up for today, or the "
    "free tier has none for it. Switch with /model, or try again after midnight "
    "Pacific time. Your API key is fine; retrying will not help."
)


def _retry_after_seconds(exc: APIStatusError) -> float | None:
    """The server's suggested wait, from the Retry-After header or the body."""
    try:
        return float(exc.response.headers.get("retry-after"))
    except (TypeError, ValueError):
        match = _RETRY_DELAY_RE.search(str(exc.body))
        return float(match.group(1)) if match else None


def _with_retries(call, *, model="", on_retry=None):
    """Run `call()`, retrying transient HTTP errors with exponential backoff.

    `on_retry(attempt, delay, exc)` is invoked before each sleep so callers can
    surface a "rate limited, retrying" notice.
    """
    for attempt in range(MAX_RETRIES + 1):
        try:
            return call()
        except APIStatusError as exc:
            if exc.status_code == 429 and _EXHAUSTED_QUOTA_RE.search(str(exc.body)):
                raise RuntimeError(QUOTA_EXHAUSTED_HINT.format(model=model)) from exc
            if exc.status_code not in RETRYABLE_STATUS or attempt == MAX_RETRIES:
                # The SDK's message omits list-shaped error bodies, which Gemini sends.
                if isinstance(exc.body, list):
                    raise RuntimeError(f"Gemini error {exc.status_code}: {exc.body}") from exc
                raise
            delay = _retry_after_seconds(exc)
            if delay is None:
                delay = min(2**attempt, MAX_BACKOFF_SECONDS) + random.uniform(0, 0.5)
            if on_retry is not None:
                on_retry(attempt + 1, delay, exc)
            time.sleep(delay)


# Text models with a free tier per Google's pricing page (Dec 2026).
FREE_TIER_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-4-hydrogen",
]

WEB_SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "web_search",
        "description": (
            "Search the web for current, real-time, or recent information not "
            "available in the model's training data (news, prices, current "
            "events, recent releases, etc.)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "The search query"}
            },
            "required": ["query"],
        },
    },
}


WEB_SEARCH_AVAILABLE_MESSAGE = {
    "role": "system",
    "content": (
        "You have a `web_search` tool that fetches live results from the "
        "internet. You are NOT offline: whenever a question needs current, "
        "real-time, or recent information (weather, news, prices, sports "
        "scores, anything about 'today' or the 'latest'), call web_search "
        "instead of replying that you cannot access the internet or lack "
        "real-time data."
    ),
}


SHORT_STYLE_MESSAGE = {
    "role": "system",
    "content": "Keep replies short and to the point.",
}


# Sent after an in-chat /norm. Without it the model tends to keep imitating the
# short replies already in the history, so we explicitly lift the brevity request.
NORM_SWITCH_MESSAGE = {
    "role": "system",
    "content": (
        "Earlier brevity requests no longer apply. Reply at a normal, "
        "natural length again, sized to the question. Don't copy the length "
        "of earlier replies."
    ),
}


def style_messages(style: str) -> list[dict]:
    """System messages for the reply style.

    'short' adds a brevity instruction; 'norm' adds none (launch default);
    'norm-switch' (after /norm mid-chat) adds an explicit instruction to lift it.
    """
    if style == "short":
        return [SHORT_STYLE_MESSAGE]
    if style == "norm-switch":
        return [NORM_SWITCH_MESSAGE]
    return []


def make_client(api_key: str, timeout_ms: int = DEFAULT_TIMEOUT_MS) -> OpenAI:
    bundle = search._ca_bundle()
    http_client = httpx.Client(verify=bundle) if bundle is not True else None
    # max_retries=0: retries are handled (and reported) by _with_retries.
    return OpenAI(
        api_key=api_key,
        base_url=BASE_URL,
        timeout=timeout_ms / 1000,
        max_retries=0,
        http_client=http_client,
    )


def current_date_system_message() -> dict:
    """A system message grounding the model in the real current date/time.

    Without this, the model falls back on its training-data cutoff to guess
    "today", which is often days/months off and makes it misjudge how recent
    web-search results actually are.
    """
    now = datetime.now()
    return {
        "role": "system",
        "content": (
            f"The current date is {now.strftime('%A, %B %d, %Y')} "
            f"({now.strftime('%Y-%m-%d')}), local time {now.strftime('%H:%M')}. "
            "Treat this as authoritative for any question involving 'today', "
            "'now', 'current', 'latest', or recent events, and when judging how "
            "recent web search results are — do not rely on your training cutoff "
            "to infer the date."
        ),
    }


def _build_messages(system: list[dict], messages: list[dict]) -> list[dict]:
    """Merge the system messages into one (the compatibility endpoint doesn't
    document how it treats several) and put it ahead of the history.
    """
    content = "\n\n".join(m["content"] for m in system)
    return [{"role": "system", "content": content}, *messages]


def _create(client: OpenAI, model: str, messages: list[dict], max_tokens: int, on_retry, **extra):
    return _with_retries(
        lambda: client.chat.completions.create(
            model=model,
            messages=messages,
            max_tokens=max_tokens,
            reasoning_effort=REASONING_EFFORT,
            **extra,
        ),
        model=model,
        on_retry=on_retry,
    )


def send_message(
    client: OpenAI,
    model: str,
    messages: list[dict],
    max_tokens: int = DEFAULT_MAX_TOKENS,
    on_retry=None,
    style: str = "norm",
) -> str:
    """Send full message history, return the assistant's reply text."""
    full_messages = _build_messages([current_date_system_message(), *style_messages(style)], messages)
    response = _create(client, model, full_messages, max_tokens, on_retry)
    return response.choices[0].message.content


def get_tool_calls(
    client: OpenAI,
    model: str,
    messages: list[dict],
    max_tokens: int = DEFAULT_MAX_TOKENS,
    on_retry=None,
    force: bool = False,
    style: str = "norm",
):
    """Ask the model (non-streaming) whether it wants to call the web_search tool
    before answering. Returns the response message; `.tool_calls` is falsy if
    the model chose to answer directly.

    `force=True` sets tool_choice="required", making the model emit a web_search
    call regardless of its own judgement — used for queries the caller already
    knows are time-sensitive, and as a fallback when a model wrongly refuses.
    """
    system = [current_date_system_message(), WEB_SEARCH_AVAILABLE_MESSAGE, *style_messages(style)]
    response = _create(
        client,
        model,
        _build_messages(system, messages),
        max_tokens,
        on_retry,
        tools=[WEB_SEARCH_TOOL],
        tool_choice="required" if force else "auto",
    )
    return response.choices[0].message


def stream_message(
    client: OpenAI,
    model: str,
    messages: list[dict],
    max_tokens: int = DEFAULT_MAX_TOKENS,
    on_retry=None,
    style: str = "norm",
):
    """Send full message history, yield reply text incrementally as it's generated.

    The rate-limit retry only covers establishing the stream; a 429 mid-stream
    (rare) still propagates.
    """
    full_messages = _build_messages([current_date_system_message(), *style_messages(style)], messages)
    stream = _create(client, model, full_messages, max_tokens, on_retry, stream=True)
    with stream as chunks:
        for chunk in chunks:
            if not chunk.choices:
                continue
            content = chunk.choices[0].delta.content
            if isinstance(content, str) and content:
                yield content
