"""assistente: text chat with the brain in the terminal."""

from __future__ import annotations

import os
import sys

import httpx

from brain.config import load_config

HELP = """Comandos:
  /foto [pergunta]    tira uma foto da webcam e pergunta sobre ela
  /projetos           lista os projetos
  /memorias [busca]   mostra o que ele lembra
  /gasto              gasto do mês
  /sair               encerra a conversa"""


class Brain:
    def __init__(self):
        config = load_config()
        self.name = config.assistant_name
        url = os.environ.get("ASSISTENTE_URL") or f"http://127.0.0.1:{config.port}"
        token = os.environ.get("ASSISTENTE_TOKEN")
        if not token:
            token_file = config.data_dir / "token"
            token = token_file.read_text(encoding="utf-8").strip() if token_file.exists() else ""
        self.http = httpx.Client(base_url=url, headers={"Authorization": f"Bearer {token}"}, timeout=180)

    def get(self, path: str, **params):
        response = self.http.get(path, params=params)
        response.raise_for_status()
        return response.json()

    def post(self, path: str, **kwargs):
        response = self.http.post(path, **kwargs)
        response.raise_for_status()
        return response.json()


def yes(question: str) -> bool:
    return input(f"{question} (s/n) ").strip().lower().startswith("s")


def take_photo() -> bytes | None:
    from cli.camera import capture_jpeg

    try:
        return capture_jpeg()
    except Exception:
        print("Não consegui tirar a foto. Confira se a webcam está ligada e livre.")
        return None


def show(brain: Brain, conversation: int, reply: dict) -> None:
    if reply.get("warning"):
        print(f"(aviso: {reply['warning']})")
    print(f"{brain.name}: {reply['text']}")
    for source in reply.get("sources") or []:
        print(f"  fonte: {source['title']} - {source['url']}")

    pending = reply.get("pending")
    if pending:
        print(pending["description"])
        accepted = yes("Confirma?")
        result = brain.post(f"/pending/{pending['id']}", json={"accept": accepted})
        print("Feito." if result.get("done") else "Cancelado, nada foi alterado.")

    if reply.get("needs_photo"):
        if yes("Posso tirar uma foto?"):
            photo = take_photo()
            if photo:
                send(brain, conversation, "Aqui está a foto.", photo)
        else:
            print("Tudo bem, sem foto.")


def send(brain: Brain, conversation: int, text: str, photo: bytes | None = None) -> None:
    files = {"image": ("foto.jpg", photo, "image/jpeg")} if photo else None
    reply = brain.post(f"/conversations/{conversation}/messages", data={"text": text}, files=files)
    show(brain, conversation, reply)


def run() -> None:
    brain = Brain()
    try:
        brain.get("/health")
    except httpx.HTTPError:
        print("O cérebro não está rodando. Abra outro terminal e rode: assistente-cerebro")
        sys.exit(1)
    try:
        conversation = brain.post("/conversations")["id"]
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 401:
            print("O token não confere. Confira ASSISTENTE_TOKEN ou o arquivo token na pasta de dados.")
            sys.exit(1)
        raise

    print(f"{brain.name} pronto. Escreva sua mensagem, ou /ajuda para ver os comandos.")
    try:
        while True:
            text = input("Você: ").strip()
            if not text:
                continue
            command, _, rest = text.partition(" ")
            try:
                if command == "/sair":
                    break
                elif command == "/ajuda":
                    print(HELP)
                elif command == "/foto":
                    photo = take_photo()
                    if photo:
                        send(brain, conversation, rest or "O que você vê nesta foto?", photo)
                elif command == "/projetos":
                    projects = brain.get("/projects")
                    for p in projects:
                        step = f" (próximo passo: {p['next_step']})" if p["next_step"] else ""
                        print(f"- {p['name']}{step}")
                    if not projects:
                        print("Nenhum projeto ainda.")
                elif command == "/memorias":
                    facts = brain.get("/facts", q=rest)
                    for f in facts:
                        print(f"- #{f['fact_id']} [{f['project']}, {f['date']}] {f['text']}")
                    if not facts:
                        print("Nada encontrado.")
                elif command == "/gasto":
                    u = brain.get("/usage")
                    spent, limit = (f"{v:.2f}".replace(".", ",") for v in (u["month_usd"], u["limit_usd"]))
                    print(f"Gasto do mês: US$ {spent} de US$ {limit}.")
                elif command.startswith("/"):
                    print("Comando desconhecido. " + HELP)
                else:
                    send(brain, conversation, text)
            except httpx.HTTPError:
                print("Não consegui falar com o cérebro. A conversa continua; tente de novo.")
    except (KeyboardInterrupt, EOFError):
        print()
    finally:
        try:
            brain.post(f"/conversations/{conversation}/end")
            print("Conversa encerrada. Vou organizar a memória em segundo plano.")
        except httpx.HTTPError:
            print("Não consegui encerrar a conversa agora. Ela será organizada na próxima abertura.")


def main() -> None:
    run()


if __name__ == "__main__":
    main()
