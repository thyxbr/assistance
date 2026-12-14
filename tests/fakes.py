"""Test doubles that never touch the network."""

from types import SimpleNamespace

from brain.projects import normalize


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
