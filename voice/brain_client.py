"""HTTP client of the brain (etapa 1 API), used by the voice server. Always asks in voice mode."""

from __future__ import annotations

import httpx

TIMEOUT = 180.0  # seconds: a reply with web search can take a while
HEALTH_TIMEOUT = 5.0

DOWN_TEXT = "Não consegui falar com o cérebro do assistente. Ele está ligado?"
SLOW_TEXT = "O cérebro demorou demais para responder. Pode perguntar de novo?"
TOKEN_TEXT = "O cérebro recusou o token. Feche tudo e abra de novo com assistente-tela."
EXPIRED_TEXT = "Esse pedido expirou ou já foi respondido. Peça de novo, se ainda quiser."


class BrainError(Exception):
    """The brain could not answer. The message is in Portuguese, ready to show."""


class BrainClient:
    def __init__(self, base_url: str, token: str, *, timeout: float = TIMEOUT, transport=None):
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
            trust_env=False,
            transport=transport,
        )

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            response = await self._client.request(method, path, **kwargs)
        except httpx.TimeoutException as e:
            raise BrainError(SLOW_TEXT) from e
        except httpx.HTTPError as e:
            raise BrainError(DOWN_TEXT) from e
        if response.status_code == 401:
            raise BrainError(TOKEN_TEXT)
        return response

    @staticmethod
    def _check(response: httpx.Response) -> None:
        if response.status_code >= 400:
            raise BrainError(f"O cérebro respondeu com erro {response.status_code}.")

    async def health(self) -> bool:
        try:
            response = await self._client.get("/health", timeout=HEALTH_TIMEOUT)
        except httpx.HTTPError:
            return False
        return response.status_code == 200

    async def start_conversation(self) -> int:
        response = await self._request("POST", "/conversations")
        self._check(response)
        return int(response.json()["id"])

    async def send(self, conversation_id: int, text: str, image: bytes | None = None) -> dict:
        files = {"image": ("foto.jpg", image, "image/jpeg")} if image else None
        response = await self._request(
            "POST", f"/conversations/{conversation_id}/messages", data={"text": text, "mode": "voice"}, files=files
        )
        self._check(response)
        return response.json()

    async def answer_pending(self, pending_id: str, accept: bool) -> bool:
        response = await self._request("POST", f"/pending/{pending_id}", json={"accept": bool(accept)})
        if response.status_code == 404:
            raise BrainError(EXPIRED_TEXT)
        if response.status_code == 409:
            detail = response.json().get("detail") or ""
            raise BrainError(f"Não deu certo: {detail}".strip())
        self._check(response)
        return bool(response.json().get("done"))

    async def end_conversation(self, conversation_id: int) -> None:
        response = await self._request("POST", f"/conversations/{conversation_id}/end")
        if response.status_code != 404:
            self._check(response)

    async def close(self) -> None:
        await self._client.aclose()
