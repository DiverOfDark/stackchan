"""The agent the voice model delegates to (agent.py), without the network."""

from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

import agent


def message(*texts, refusal=None):
    content = [SimpleNamespace(type="output_text", text=t) for t in texts]
    if refusal:
        content.append(SimpleNamespace(type="refusal", refusal=refusal))
    return SimpleNamespace(type="message", content=content)


def item(kind):
    return SimpleNamespace(type=kind)


def reply(*output, status="completed", error=None):
    return SimpleNamespace(output=list(output), status=status, error=error)


class FakeClient:
    """Stands in for AsyncOpenAI: returns the scripted replies in order."""

    def __init__(self, *replies):
        self._replies = list(replies)
        self.requests: list[dict] = []
        self.responses = SimpleNamespace(create=self._create)

    async def _create(self, **request):
        self.requests.append(request)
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


def test_final_text_is_what_follows_the_last_search():
    output = [
        item("reasoning"),
        message("Let me look that up."),
        item("web_search_call"),
        item("reasoning"),
        message("Tomorrow is ", "five degrees and cloudy."),
    ]
    assert agent.final_text(output) == "Tomorrow is five degrees and cloudy."
    assert agent.final_text([item("web_search_call")]) == ""


def test_final_text_drops_source_links():
    cited = "Sydney will host the awards. ([example.com](https://example.com/a?utm_source=openai)) More [here](https://b.example/x)."
    assert agent.final_text([message(cited)]) == "Sydney will host the awards. More."
    assert agent.final_text([message("Use f(x) and [brackets] freely (really).")]) == "Use f(x) and [brackets] freely (really)."


def test_final_text_turns_a_refusal_into_a_sentence():
    assert "declined" in agent.final_text([message(refusal="I can't help with that.")])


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
    fake = client(reply(item("web_search_call"), message("Half past six.")))
    history = [{"role": "user", "content": "What time is it?"}, {"role": "assistant", "content": "One moment."}]
    assert await agent.delegate("Persona.", history) == "Half past six."
    (request,) = fake.requests
    assert request["model"] == agent.AGENT_MODEL
    assert request["input"] == [{"role": "user", "content": "What time is it?"}]
    assert request["instructions"].startswith("Persona. You are the reasoning backend")
    assert request["tools"] == [{"type": "web_search"}]
    assert request["reasoning"] == {"effort": agent.AGENT_EFFORT}
    assert request["store"] is False


async def test_delegate_raises_when_the_model_fails(client):
    client(reply(status="failed", error="server_error"))
    with pytest.raises(RuntimeError, match="server_error"):
        await agent.delegate("P.", [{"role": "user", "content": "x"}])


async def test_delegate_needs_a_request(client):
    fake = client()
    with pytest.raises(ValueError):
        await agent.delegate("P.", [{"role": "assistant", "content": "Hello."}])
    assert fake.requests == []
