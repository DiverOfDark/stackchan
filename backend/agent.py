"""The agent the voice model delegates to: one Claude request with web search.

The voice model (live_engine.py) has no tools. What it cannot answer alone
arrives here as the conversation so far, and the answer goes back as plain text
for it to say.

Web search is the only tool. Requests that need anything else (the home, the
owner's accounts or files) are answered with a sentence saying so.
"""

from __future__ import annotations

import os
from datetime import datetime
from zoneinfo import ZoneInfo

from anthropic import AsyncAnthropic

# The key is read from ANTHROPIC_API_KEY by the client itself.
AGENT_MODEL = os.getenv("AGENT_MODEL", "") or "claude-haiku-5-5"
# How much the model thinks before answering. The user is waiting for a spoken
# answer, so the default is the quickest level.
AGENT_EFFORT = os.getenv("AGENT_EFFORT", "") or "low"
# Where the robot is and its time zone, so that "what is the weather" and "what
# time is it" need no question back.
AGENT_LOCATION = os.getenv("AGENT_LOCATION", "")
AGENT_TIMEZONE = os.getenv("AGENT_TIMEZONE", "") or "UTC"
AGENT_MAX_SEARCHES = int(os.getenv("AGENT_MAX_SEARCHES", "5"))
# Under LIVE_DELEGATION_TIMEOUT_SECS (120), so a slow request fails here with a
# clear error before the voice session gives up on it.
REQUEST_TIMEOUT_S = 90.0
# A long search can stop with "pause_turn"; sending the turn back resumes it.
MAX_RESUMES = 3

AGENT_INSTRUCTION = (
    "You are the reasoning backend of a voice robot. A fast voice model talks "
    "to the user and has passed this request to you. Do the work and return "
    "only the result as plain text the voice model can say aloud: no markdown, "
    "lists, emoji, links or code; spell out units and times. Answer in the "
    "language of the user's last message, in one to three sentences unless "
    "more was asked for. Your only tool is web search: use it for anything "
    "current or anything you are not sure of. You cannot control devices, read "
    "the owner's accounts or files, or remember things between conversations; "
    "when a request needs one of those, say in one sentence that you cannot do it."
)

_client: AsyncAnthropic | None = None


def _get_client() -> AsyncAnthropic:
    global _client
    if _client is None:
        _client = AsyncAnthropic(timeout=REQUEST_TIMEOUT_S, max_retries=1)
    return _client


def situation(now: datetime | None = None) -> str:
    """The time and place sentence for the system prompt."""
    now = now or datetime.now(ZoneInfo(AGENT_TIMEZONE))
    text = f"It is {now:%A, %d %B %Y, %H:%M} ({AGENT_TIMEZONE})."
    if AGENT_LOCATION:
        text += f" The robot and its owner are in {AGENT_LOCATION}."
    return text


def to_messages(history: list[dict]) -> list[dict]:
    """Turn the voice transcript into Messages API turns.

    Empty turns are dropped and neighbours with the same role are merged. The
    result starts and ends with the user: the API rejects a conversation that
    ends with the assistant, and what the voice model said after the request is
    only its "I'm on it" sentence.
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


def final_text(content: list) -> str:
    """The answer: the text after the last tool block.

    Text before a search ("Let me look that up") is not part of the answer.
    Search results split the answer into several text blocks, which join
    without a separator.
    """
    parts: list[str] = []
    for block in content:
        if block.type == "text":
            parts.append(block.text)
        elif block.type != "thinking":
            parts = []
    return "".join(parts).strip()


async def delegate(system_prompt: str, history: list[dict]) -> str:
    """Run one delegated request and return the text to say."""
    messages = to_messages(history)
    if not messages:
        raise ValueError("nothing was asked")
    request = dict(
        model=AGENT_MODEL,
        max_tokens=16000,
        system=f"{system_prompt} {AGENT_INSTRUCTION} {situation()}",
        tools=[{"type": "web_search_20260318", "name": "web_search", "max_uses": AGENT_MAX_SEARCHES}],
        output_config={"effort": AGENT_EFFORT},
    )
    client = _get_client()
    response = await client.messages.create(messages=messages, **request)
    for _ in range(MAX_RESUMES):
        if response.stop_reason != "pause_turn":
            break
        # The paused turn goes back unchanged, and so does the container the
        # search ran in, or the resumed turn starts in a new one.
        messages.append({"role": "assistant", "content": response.content})
        if getattr(response, "container", None):
            request["container"] = response.container.id
        response = await client.messages.create(messages=messages, **request)
    if response.stop_reason == "pause_turn":
        raise RuntimeError(f"still searching after {MAX_RESUMES} resumes")
    if response.stop_reason == "refusal":
        return "The assistant declined this request. Tell the user it will not help with that."
    return final_text(response.content)
