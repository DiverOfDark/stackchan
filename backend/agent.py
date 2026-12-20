"""The agent the voice model delegates to: one OpenAI request with web search.

The voice model (live_engine.py) has no tools. What it cannot answer alone
arrives here as the conversation so far, and the answer goes back as plain text
for it to say.

Web search is the only tool. Requests that need anything else (the home, the
owner's accounts or files) are answered with a sentence saying so.
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from openai import AsyncOpenAI

# The key is the voice model's: the client reads OPENAI_API_KEY itself.
# gpt-6-luna answered a searched question in about 1.5 s where gpt-6.2-sol and
# gpt-6.3-astra took 3.5 to 5 s, with the same answers (measured 2026-12-20).
AGENT_MODEL = os.getenv("AGENT_MODEL", "") or "gpt-6-luna"
# How much the model reasons before answering. The user is waiting for a
# spoken answer, so the default is a quick level.
AGENT_EFFORT = os.getenv("AGENT_EFFORT", "") or "low"
# Where the robot is and its time zone, so that "what is the weather" and "what
# time is it" need no question back.
AGENT_LOCATION = os.getenv("AGENT_LOCATION", "")
AGENT_TIMEZONE = os.getenv("AGENT_TIMEZONE", "") or "UTC"
# Under LIVE_DELEGATION_TIMEOUT_SECS (120), so a slow request fails here with a
# clear error before the voice session gives up on it.
REQUEST_TIMEOUT_S = 90.0

AGENT_INSTRUCTION = (
    "You are the reasoning backend of a voice robot. A fast voice model talks "
    "to the user and has passed this request to you. Do the work and return "
    "only the result as plain text the voice model can say aloud: no markdown, "
    "lists, emoji, links, source names in brackets or code; spell out units "
    "and times. Answer in the language of the user's last message, in one to "
    "three sentences unless more was asked for. Your only tool is web search: "
    "use it for anything current or anything you are not sure of. You cannot "
    "control devices, read the owner's accounts or files, or remember things "
    "between conversations; when a request needs one of those, say in one "
    "sentence that you cannot do it."
)

# Search answers cite their sources inline as markdown links, usually in
# parentheses: "... awards. ([example.com](https://example.com/a))". Nobody
# wants a URL read aloud.
_CITATION = re.compile(r"\s*\(?\[[^\]]*\]\(https?://[^)\s]*\)\)?")

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(timeout=REQUEST_TIMEOUT_S, max_retries=1)
    return _client


def situation(now: datetime | None = None) -> str:
    """The time and place sentence for the instructions."""
    now = now or datetime.now(ZoneInfo(AGENT_TIMEZONE))
    text = f"It is {now:%A, %d %B %Y, %H:%M} ({AGENT_TIMEZONE})."
    if AGENT_LOCATION:
        text += f" The robot and its owner are in {AGENT_LOCATION}."
    return text


def to_messages(history: list[dict]) -> list[dict]:
    """Turn the voice transcript into the request's input messages.

    Empty turns are dropped and neighbours with the same role are merged. The
    result starts and ends with the user: what the voice model said after the
    request is only its "I'm on it" sentence, and the request is what has to be
    answered.
    """
    turns: list[dict] = []
    for turn in history:
        role, text = turn.get("role"), (turn.get("content") or "").strip()
        if role not in ("user", "assistant") or not text:
            continue
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"] += "\n" + text
        else:
            turns.append({"role": role, "content": text})
    while turns and turns[-1]["role"] == "assistant":
        turns.pop()
    while turns and turns[0]["role"] == "assistant":
        turns.pop(0)
    return turns


def final_text(output: list) -> str:
    """The answer: the message text after the last search.

    A message before a search ("Let me look that up") is not part of the
    answer, and neither are the links to its sources. A refusal is returned as
    a sentence the robot can say.
    """
    parts: list[str] = []
    for item in output:
        if item.type == "message":
            for content in item.content:
                if content.type == "output_text":
                    parts.append(content.text)
                elif content.type == "refusal":
                    return "The assistant declined this request. Tell the user it will not help with that."
        elif item.type != "reasoning":
            parts = []
    return _CITATION.sub("", "".join(parts)).strip()


async def delegate(system_prompt: str, history: list[dict]) -> str:
    """Run one delegated request and return the text to say."""
    messages = to_messages(history)
    if not messages:
        raise ValueError("nothing was asked")
    response = await _get_client().responses.create(
        model=AGENT_MODEL,
        instructions=f"{system_prompt} {AGENT_INSTRUCTION} {situation()}",
        input=messages,
        tools=[{"type": "web_search"}],
        reasoning={"effort": AGENT_EFFORT},
        # What was said to the robot is not kept at OpenAI after the answer.
        store=False,
    )
    if response.status == "failed":
        raise RuntimeError(f"the model failed: {response.error}")
    return final_text(response.output)
