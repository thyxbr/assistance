"""Test doubles that never touch the network."""

from brain.projects import normalize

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
