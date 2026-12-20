"""The agent the voice model delegates to (agent.py), without the network."""

from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

import agent


def text(value):
    return SimpleNamespace(type="text", text=value)


def other(kind):
    return SimpleNamespace(type=kind)


def reply(*content, stop_reason="end_turn", container=None):
    return SimpleNamespace(content=list(content), stop_reason=stop_reason, container=container)


class FakeClient:
    """Stands in for AsyncAnthropic: returns the scripted replies in order."""

    def __init__(self, *replies):
        self._replies = list(replies)
        self.requests: list[dict] = []
        self.messages = SimpleNamespace(create=self._create)

    async def _create(self, **request):
        # The caller keeps appending to one list; keep what was sent each time.
        self.requests.append({**request, "messages": list(request["messages"])})
        return self._replies.pop(0)


@pytest.fixture
def client(monkeypatch):
    def install(*replies):
        fake = FakeClient(*replies)
        monkeypatch.setattr(agent, "_get_client", lambda: fake)
        return fake

    return install


def test_to_messages_ends_with_the_user():
    history = [
        {"role": "assistant", "content": "Слушаю."},
        {"role": "user", "content": "Какая завтра"},
        {"role": "user", "content": " погода? "},
        {"role": "assistant", "content": ""},
        {"role": "assistant", "content": "Сейчас посмотрю."},
    ]
    assert agent.to_messages(history) == [{"role": "user", "content": "Какая завтра\nпогода?"}]


def test_to_messages_keeps_earlier_turns():
    history = [
        {"role": "user", "content": "Who won?"},
        {"role": "assistant", "content": "The home team."},
        {"role": "user", "content": "By how much?"},
        {"role": "system", "content": "ignored"},
    ]
    assert agent.to_messages(history) == history[:3]


def test_final_text_is_what_follows_the_last_tool_block():
    content = [
        other("thinking"),
        text("Let me look that up."),
        other("server_tool_use"),
        other("web_search_tool_result"),
        text("Tomorrow is "),
        other("thinking"),
        text("five degrees and cloudy."),
    ]
    assert agent.final_text(content) == "Tomorrow is five degrees and cloudy."
    assert agent.final_text([other("server_tool_use")]) == ""


def test_situation_names_time_and_place(monkeypatch):
    monkeypatch.setattr(agent, "AGENT_LOCATION", "Berlin, Germany")
    monkeypatch.setattr(agent, "AGENT_TIMEZONE", "Europe/Berlin")
    now = datetime(2026, 12, 20, 18, 5, tzinfo=ZoneInfo("Europe/Berlin"))
    assert agent.situation(now) == (
        "It is Sunday, 20 December 2026, 18:05 (Europe/Berlin). The robot and its owner are in Berlin, Germany."
    )
    monkeypatch.setattr(agent, "AGENT_LOCATION", "")
    assert agent.situation(now) == "It is Sunday, 20 December 2026, 18:05 (Europe/Berlin)."
    assert "Europe/Berlin" in agent.situation()   # the zone data is installed


async def test_delegate_sends_one_request_with_web_search(client):
    fake = client(reply(text("Half past six.")))
    answer = await agent.delegate("Persona.", [{"role": "user", "content": "What time is it?"}, {"role": "assistant", "content": "One moment."}])
    assert answer == "Half past six."
    (request,) = fake.requests
    assert request["model"] == agent.AGENT_MODEL
    assert request["messages"] == [{"role": "user", "content": "What time is it?"}]
    assert request["system"].startswith("Persona. You are the reasoning backend")
    assert request["tools"] == [{"type": "web_search_20260318", "name": "web_search", "max_uses": agent.AGENT_MAX_SEARCHES}]
    assert request["output_config"] == {"effort": agent.AGENT_EFFORT}
    assert "container" not in request


async def test_delegate_resumes_a_paused_search(client):
    paused = reply(other("server_tool_use"), stop_reason="pause_turn", container=SimpleNamespace(id="c1"))
    fake = client(paused, reply(other("web_search_tool_result"), text("Done.")))
    assert await agent.delegate("P.", [{"role": "user", "content": "Find it"}]) == "Done."
    first, second = fake.requests
    assert "container" not in first
    assert second["container"] == "c1"
    assert second["messages"] == [
        {"role": "user", "content": "Find it"},
        {"role": "assistant", "content": paused.content},
    ]


async def test_delegate_gives_up_on_a_search_that_never_finishes(client):
    client(*[reply(other("server_tool_use"), stop_reason="pause_turn") for _ in range(agent.MAX_RESUMES + 1)])
    with pytest.raises(RuntimeError, match="still searching"):
        await agent.delegate("P.", [{"role": "user", "content": "Find it"}])


async def test_delegate_reports_a_refusal(client):
    client(reply(stop_reason="refusal"))
    assert "declined" in await agent.delegate("P.", [{"role": "user", "content": "x"}])


async def test_delegate_needs_a_request(client):
    fake = client()
    with pytest.raises(ValueError):
        await agent.delegate("P.", [{"role": "assistant", "content": "Hello."}])
    assert fake.requests == []
