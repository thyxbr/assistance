# Assistente pessoal

Assistente de voz geral, organizado por projetos, que roda no PC Windows e depois vai para um servidor privado.

## Agora: etapa 1

Implemente `docs/superpowers/plans/2026-12-08-cerebro-etapa-1.md`, uma tarefa por vez, com TDD e um commit por tarefa.

- Antes de começar uma tarefa, diga qual é. No fim, mostre o resultado dos testes.
- Pare e pergunte se o plano estiver errado ou se faltar uma decisão. Não mude o plano sozinho.
- O usuário está aprendendo: explique em português simples o que cada tarefa fez.

## Regras

- Código em inglês; mensagens ao usuário em português do Brasil.
- Esta pasta está no OneDrive. O ambiente Python fica fora dela, em `%LOCALAPPDATA%\Assistente\venv`, e os dados em `%LOCALAPPDATA%\Assistente`.
- Nunca grave chaves de API em arquivos do projeto nem as mostre na tela. A chave fica no Gerenciador de Credenciais do Windows (`keyring`).
- Não faça `git push` sem o usuário pedir.

## Projetos aprovados

Leia antes de começar. Eles explicam o porquê de cada decisão do plano.

- `docs/projeto/assistente.md`: o assistente inteiro, com todas as etapas
- `docs/projeto/memoria.md`: como a memória funciona
- `docs/projeto/prototipo-tela.html`: protótipo da tela (etapa 2, não agora)

Se o plano e esses documentos discordarem, vale o plano para a etapa 1. Avise o usuário da diferença.
