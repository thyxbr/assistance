"""Test doubles that never touch the network."""

import json
from itertools import count
from types import SimpleNamespace

import anthropic
import httpx2

from brain.projects import normalize

_ids = count(1)


class ScriptedLLM:
    """Fake brain.llm.LLM: returns scripted responses in order, then plain 'ok'."""

    def __init__(self):
        self.replies = []
        self.params = []

    @property
    def calls(self):
        return len(self.params)

    def create(self, kind, **params):
        self.params.append(params)
        reply = self.replies.pop(0) if self.replies else "ok"
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, str):
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text=reply)], stop_reason="end_turn", usage=usage()
            )
        return reply

    def month_cost(self):
        return 0.0


def tool(tool_name, /, **args):
    """A Claude response that calls one tool."""
    block = SimpleNamespace(type="tool_use", id=f"toolu_{next(_ids)}", name=tool_name, input=args)
    return SimpleNamespace(content=[block], stop_reason="tool_use", usage=usage())


def ConnectionFailure():
    return anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))


def script(engine, *replies):
    engine.llm.replies.extend(replies)


def usage(input_tokens=0, output_tokens=0, cache_read=0, cache_write=0, searches=0):
    """Same shape as the SDK's response.usage."""
    return SimpleNamespace(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_input_tokens=cache_read,
        cache_creation_input_tokens=cache_write,
        server_tool_use=SimpleNamespace(web_search_requests=searches),
    )


class FakeClient:
    """Stands in for anthropic.Anthropic(): records calls, returns canned messages."""

    def __init__(self, replies=None):
        self.calls = []
        self.replies = list(replies or [])
        self.messages = SimpleNamespace(create=self._create)
        self.beta = SimpleNamespace(messages=self.messages)

    def _create(self, **params):
        self.calls.append(params)
        if self.replies:
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text="ok")],
            stop_reason="end_turn",
            usage=usage(input_tokens=10, output_tokens=5),
        )

# Each concept is one dimension: texts that share a concept are similar.
CONCEPTS = [
    ("servo", "motor"),
    ("fonte",),
    ("ship", "navio"),
]
DIMS = len(CONCEPTS) + 2
FACT_NOISE = DIMS - 2   # facts with no concept point here
QUERY_NOISE = DIMS - 1  # queries with no concept point here, far from every fact


def _vector(text: str, noise: int) -> list[float]:
    plain = normalize(text)
    vec = [0.0] * DIMS
    for dim, words in enumerate(CONCEPTS):
        if any(w in plain for w in words):
            vec[dim] = 1.0
    if not any(vec):
        vec[noise] = 1.0
    return vec


class FakeEmbedder:
    model = "fake"

    def query(self, text):
        return _vector(text, QUERY_NOISE)

    def documents(self, texts):
        return [_vector(t, FACT_NOISE) for t in texts]


class DownEmbedder:
    """Ollama is closed."""

    model = "fake"

    def query(self, text):
        return None

    def documents(self, texts):
        return None


class JsonLLM:
    """Fake brain.llm.LLM for calls that answer in JSON. Without a script it answers with
    valid, empty JSON (no groups, empty profile). `returns` queues dicts, strings or exceptions."""

    def __init__(self):
        self.queue = []
        self.params = []
        self.kinds = []

    def returns(self, *replies):
        self.queue.extend(replies)

    @property
    def calls(self):
        return len(self.params)

    @property
    def all_prompts(self):
        parts = []
        for params in self.params:
            parts.append(str(params.get("system", "")))
            parts += [str(m["content"]) for m in params["messages"]]
        return "\n".join(parts)

    def create(self, kind, **params):
        self.kinds.append(kind)
        self.params.append(params)
        reply = self.queue.pop(0) if self.queue else {"groups": [], "profile": ""}
        if isinstance(reply, Exception):
            raise reply
        text = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn", usage=usage())

    def month_cost(self):
        return 0.0


class DownLLM:
    """Claude is unreachable."""

    def create(self, kind, **params):
        raise ConnectionFailure()

    def month_cost(self):
        return 0.0


def groups(*items):
    return {"groups": list(items)}


def profile(text):
    return {"profile": text}


DEFAULT_BRAIN_REPLY = {
    "text": "Hoje é segunda.", "project": None, "panel": None, "sources": [], "pending": None,
    "needs_photo": False, "warning": None,
}


class FakeBrain:
    """In-memory stand-in for voice.brain_client.BrainClient (no HTTP, no Claude)."""

    def __init__(self):
        self.up = True
        self.fail = False
        self.reply = dict(DEFAULT_BRAIN_REPLY)
        self.delay = 0.0
        self.start_delay = 0.0
        self.sent = []
        self.sent_to = []  # conversation id of each send
        self.images = []
        self.answers = []
        self.started = 0
        self.ended = []
        self.closed = False

    def _maybe_fail(self):
        if self.fail:
            from voice.brain_client import BrainError

            raise BrainError("Não consegui falar com o cérebro do assistente. Ele está ligado?")

    async def health(self):
        return self.up

    async def start_conversation(self):
        import asyncio

        self._maybe_fail()
        self.started += 1
        started = self.started
        await asyncio.sleep(self.start_delay)
        return started

    async def send(self, conversation_id, text, image=None):
        import asyncio

        self.sent.append((text, "voice"))
        self.sent_to.append(conversation_id)
        self.images.append(image)
        self._maybe_fail()
        await asyncio.sleep(self.delay)
        return dict(self.reply)

    async def answer_pending(self, pending_id, accept):
        self.answers.append((pending_id, accept))
        self._maybe_fail()
        return accept

    async def end_conversation(self, conversation_id):
        self.ended.append(conversation_id)

    async def close(self):
        self.closed = True
