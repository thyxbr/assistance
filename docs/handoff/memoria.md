# Handoff: trilha memória (manutenção da memória)

Plano: `docs/superpowers/plans/2026-12-14-memoria-manutencao.md`, tarefas 1 a 5, todas feitas.
Nada foi instalado nem baixado. Só foram usados `cryptography` e `keyring`, que já estavam no venv.

## O que o integrador precisa fazer

- `pyproject.toml`: adicionar `cryptography` nas dependências e o script `assistente-backup = "brain.backup:main"`.
- `README.md`: explicar a cópia diária e a chave:
  - a pasta padrão é `%OneDrive%\Assistente\backups`, com arquivos `assistente-AAAA-MM-DD.db.enc` (30 dias);
  - a chave é criada sozinha na primeira cópia e fica no Gerenciador de Credenciais (serviço `assistente`, usuário `backup-key`);
  - exportar a chave para guardar fora do PC: `assistente-backup --export-key` (pergunta s/n e mostra a chave);
  - restaurar: `assistente-backup --restore ARQUIVO [--to PASTA]` grava em `dados\restore`, nunca sobrescreve, e explica como trocar o banco com o cérebro fechado;
  - sem a chave não há como abrir as cópias;
  - as fotos não entram na cópia, só o banco.
- No primeiro start real do cérebro (`assistente-cerebro`, depois do trabalho de partida): migração 3 do banco real, criação da chave no keyring, primeira cópia no OneDrive e a primeira limpeza (que faz uma ou duas chamadas ao Claude, tipo de uso `cleanup`). Depois, uma conferência por hora.
- Variáveis: `ASSISTENTE_BACKUP_DIR` (pasta, ou `off`), `ASSISTENTE_BACKUP_KEEP_DAYS` (30), `ASSISTENTE_BACKUP_KEY` (base64 de 32 bytes, para servidor e testes).

## Interfaces novas

- `brain/meta.py`: `get_meta`, `set_meta`, `delete_meta`. Chaves: `profile`, `last_backup_at`, `last_cleanup_at`, `last_maintenance_error`.
- `brain/db.py`: `SCHEMA_VERSION = 3`; `MIGRATIONS` mapeia versão para uma tupla de comandos; a migração roda em uma transação com o aumento de versão e aguenta ser repetida.
- `brain/cleanup.py`: `run_cleanup(db, llm, embedder) -> CleanupResult`, `duplicate_groups`, `merge_group`, `refresh_profile` (levanta `CleanupSkipped` se o Claude não puder ser usado).
- `brain/backup.py`: `create_backup`, `restore_backup`, `prune_backups`, `list_backups`, `get_backup_key`, `encrypt`, `decrypt`, `main`.
- `brain/maintenance.py`: `run_due`, `status`.
- `brain/api.py`: `GET /maintenance`, `POST /maintenance/run` (`{backup: true, cleanup: false}`); `create_app(..., run_maintenance=False)`; só `main()` liga a thread. `app.state.last_activity()` e `app.state.maintenance_thread` existem para testes.
- `brain/projects.py`: `merge_preview`, `merge_projects`; ferramenta `merge_projects` em `brain/tools.py`; `PendingAction("merge_projects", {source_id, target_id})`.
- `brain/memory.py`: `forget_facts` agora apaga também os fatos juntados (cadeia de `merged_into`).
- `tests/fakes.py` (acréscimos): `JsonLLM`, `DownLLM`, `groups`, `profile`. `tests/conftest.py`: fixtures `llm` e `fake_keyring`.

## Desvios e observações

- Teste `test_skipped_cleanup_is_tried_again` do plano: o banco do teste precisa de ao menos um fato em Geral (senão a limpeza não chama o Claude e não há o que "pular"). Adicionei um fato.
- Uma limpeza incompleta (`skipped`) também entra em `errors` e em `last_maintenance_error`, para o usuário saber por quê. `last_cleanup_at` só é gravado sem `skipped`.
- A primeira limpeza vence assim que não há `last_cleanup_at` (primeiro start). `POST /maintenance/run` com `cleanup: false` não força, mas roda o que estiver vencido.
- Cabeçalho autenticado (AAD) da cópia = `ASSTBKP1` + nonce (20 bytes).
- A limpeza e a cópia seguram o lock do banco enquanto rodam (a limpeza espera 5 minutos sem mensagens).
- Saída do `python -m brain.backup` é UTF-8; em consoles antigos os acentos podem sair trocados.
- Conferência manual feita com pastas temporárias e chave de teste: `--now`, `--list` e `--restore` funcionaram, sem sobras em `dados\tmp`.
