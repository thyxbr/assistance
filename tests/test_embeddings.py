import json
import threading

import httpx

from brain import embeddings
from brain.embeddings import Embedder


class FakeOllama:
    """Ollama whose model is unloaded: queries with the short deadline time out until a call with
    the long deadline loads the model; from then on everything answers."""

    def __init__(self):
        self.calls = []  # (inputs, keep_alive, timeout)
        self.loaded = threading.Event()
        self.release = threading.Event()
        self.release.set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        timeout = request.extensions["timeout"]["read"]
        self.calls.append((body["input"], body["keep_alive"], timeout))
        if timeout < embeddings.DOCUMENTS_TIMEOUT and not self.loaded.is_set():
            raise httpx.ReadTimeout("model still loading", request=request)
        self.release.wait(5)
        self.loaded.set()
        return httpx.Response(200, json={"embeddings": [[0.1, 0.2] for _ in body["input"]]})


def embedder_with(ollama):
    e = Embedder("http://ollama", "fake-model")
    e._http = httpx.Client(transport=httpx.MockTransport(ollama))
    return e


def test_keeps_the_model_loaded_for_a_day():
    ollama = FakeOllama()
    ollama.loaded.set()
    embedder_with(ollama).query("oi")
    assert ollama.calls[0][1] == "24h"


def test_query_timeout_warms_the_model_for_the_next_question():
    ollama = FakeOllama()
    e = embedder_with(ollama)
    assert e.query("fonte de 5 V") is None  # cold model: the short deadline runs out
    assert e.wait_warm_up(5)
    warm = [c for c in ollama.calls if c[2] == embeddings.DOCUMENTS_TIMEOUT]
    assert len(warm) == 1
    assert e.query("fonte de 5 V") == [0.1, 0.2]


def test_only_one_warm_up_at_a_time():
    ollama = FakeOllama()
    ollama.release.clear()  # the warm-up hangs until released
    e = embedder_with(ollama)
    for _ in range(3):
        assert e.query("oi") is None
    ollama.release.set()
    assert e.wait_warm_up(5)
    assert len([c for c in ollama.calls if c[2] == embeddings.DOCUMENTS_TIMEOUT]) == 1


def test_connection_refused_does_not_start_a_warm_up():
    def closed(request):
        raise httpx.ConnectError("refused", request=request)

    e = Embedder("http://ollama", "fake-model")
    e._http = httpx.Client(transport=httpx.MockTransport(closed))
    assert e.query("oi") is None
    assert e._warm_thread is None
