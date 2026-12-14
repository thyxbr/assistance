# Cérebro do assistente: projeto da memória

Dec 8, 2026 · @Henrique

O assistente guarda tudo no seu PC, carrega só um resumo curto em cada conversa e busca o resto quando precisa.

## Como funciona

```
Você pergunta ──► Busca rápida no PC (palavra + significado) ──► Claude responde
                        │  até 5 lembranças, ou nenhuma            ▲     ▲
                        ▼                                          │     │ ficha curta, sempre junto
              Memória completa no PC ◄── busca funda, se faltar ───┘     │
                        ▲                                                │
                        └──── fatos novos e correções ◄── Organizador ───┘ (depois da conversa)
```

A busca rápida roda no PC a cada pergunta. Se nada for relevante, nenhuma lembrança é enviada. Se o Claude precisar de mais, ele mesmo pede uma busca mais funda, por assunto ou período.

## Projetos e tópicos

Tudo o que é específico fica dentro de um projeto. O que vale sempre, como suas preferências, fica em Geral.

- **Projeto:** tem objetivo, onde vocês pararam, próximo passo e uma ficha própria. Exemplos: Eletrônica, Inglês, Casa.
- **Tópicos:** são as divisões de cada projeto e mudam conforme o assunto. Eletrônica pode ter Lições, Peças e Decisões; Inglês, Vocabulário e Exercícios.
- **Abrir por voz:** em "vamos continuar o projeto de eletrônica", ele carrega a ficha do projeto e conta onde vocês pararam. O resto continua na memória até ser necessário.
- **Busca:** com um projeto aberto, ele procura nesse projeto e em Geral. Só olha os outros se você pedir ou se não achar nada, e avisa de onde veio.
- **Sem projeto:** a conversa começa em Geral, que pode buscar em tudo. Se o assunto for claramente de um projeto, ele sugere abrir.
- **Organização:** ele cria tópicos sozinho quando um assunto se repete, mas só cria, junta ou apaga projetos com o seu ok. Você pode mover itens e arquivar projetos por voz.

## As camadas da memória

Cada tipo de informação tem um lugar. Só a primeira camada vai em toda conversa.

| Camada | Exemplo | Quando é usada |
| --- | --- | --- |
| Ficha curta | Quem você é, lista de projetos e ficha do projeto aberto | Sempre, com até 800 tokens |
| Conversa atual | O que vocês falaram agora há pouco | Durante a conversa, com resumo da parte antiga |
| Fatos | "Prefere fonte de 5 V na bancada" | Quando a busca acha algo relevante |
| Tabelas exatas | 3 servos SG90, lição 4 concluída | Consulta direta, sem busca semântica |
| Conversas originais | O diálogo inteiro de 12 de janeiro | Para conferir um detalhe |
| Arquivos | Fotos da bancada, manuais de peças | Pela descrição em texto de cada um |

Quantidade de peças fica em tabela porque embedding acha coisas parecidas, mas não sabe contar.

**Meta de consumo:** até 1.500 tokens de memória por pergunta, com um mês ou com cinco anos de uso. A busca funda pode passar disso quando for necessária.

## Como ele guarda

1. A conversa original é salva inteira, na hora.
2. No fim da conversa, o Organizador extrai fatos curtos, um por linha. Cada fato leva projeto, tópico, data, origem e um link para o trecho original.
3. Se um fato novo contradiz um antigo, o antigo recebe data de fim. Ele sai das buscas normais, mas continua no histórico.
4. Uma vez por semana, ele junta repetições e atualiza a ficha curta.
5. "Lembra disso" grava na hora. "Esquece isso" apaga de verdade o fato, o trecho original e o vetor. As cópias de segurança antigas expiram em 30 dias.

Conteúdo da internet nunca vira fato sobre você. Ele entra marcado como pesquisa, com link e data, porque uma página maliciosa pode tentar plantar instruções na memória.

## Como ele lembra

1. **Duas buscas juntas:** por significado, com embedding, e por palavra exata. A primeira entende "aquele motorzinho"; a segunda acha "SG90".
2. **Filtro:** projeto aberto e Geral, período e só fatos ainda válidos.
3. **Ordem:** relevância primeiro; data e importância só desempatam.
4. **Corte:** vão no máximo 5 fatos. Abaixo da nota mínima, não vai nenhum.
5. **Honestidade:** sem lembrança, ele diz que não lembra, em vez de inventar.

## Tecnologia

Tudo cabe em um arquivo SQLite, sem servidor.

| Peça | Escolha |
| --- | --- |
| Banco | SQLite |
| Busca por palavra | FTS5, que já vem no SQLite |
| Busca por significado | sqlite-vec |
| Embedding | EmbeddingGemma 300M, rodando no PC |
| Organizador | API do Claude, uma vez por conversa |

## O que a pesquisa mostrou

- **Simples compete com complexo.** Em um [teste controlado](https://arxiv.org/pdf/2606.29914), o Mem0 empatou com uma busca comum com bom embedding (72,7% e 73,9%). Gravar custou cerca de 50 vezes mais.
- **Fatos curtos são mais fáceis de achar.** No [MemX](https://arxiv.org/pdf/2603.16171), a memória certa apareceu entre as 5 primeiras em 51,6% das vezes com fatos e em 24,6% com conversas inteiras. Ainda é pouco, por isso existem a busca funda e o texto original.
- **É rápido.** No mesmo estudo, buscar em 220 mil fatos levou 88 ms em média. Ele usa outro índice, então vamos medir no seu PC.
- **Datas ajudam.** Filtrar por período melhorou a recuperação em 11,3% nas perguntas sobre tempo, no [LongMemEval](https://arxiv.org/pdf/2410.10813).
- **Modelo pequeno basta em português.** O EmbeddingGemma 300M ficou em 13º entre 93 modelos no [MTEB-BR](https://arxiv.org/pdf/2607.04581), a 0,033 do líder.
- **Juntar as duas buscas nem sempre ganha.** Em [outro teste com SQLite](https://arxiv.org/pdf/2608.24060), a fusão perdeu para a melhor busca isolada em 7 de 8 bases. Ela fica porque códigos de peças pedem palavra exata, mas o peso será ajustado com as suas perguntas.

## Abordagens consideradas

- **Memória própria em SQLite (recomendada):** pequena, barata, fácil de inspecionar e sua. Exige escrever e testar as regras.
- **Sistema pronto, como Mem0, Letta ou Zep:** traz mais recursos, mas também mais peças para manter e, em alguns, muitas chamadas de IA para gravar.
- **Só arquivos de texto, com a ferramenta de memória do Claude:** o começo mais simples, mas a organização depende do modelo e não há busca por significado.

## Como evolui

Os níveis 1 a 3 entram na primeira versão do assistente. Os outros só entram quando o sinal aparecer.

| Nível | O que entra | Sinal para começar |
| --- | --- | --- |
| 1. Base | Projetos, tópicos, conversas, fatos, tabelas, fichas e busca por palavra | Agora, na etapa 1 do assistente |
| 2. Significado | Embeddings e as duas buscas juntas | Logo depois do nível 1 |
| 3. Organização | Datas de validade, correções e limpeza semanal | Antes da etapa de voz |
| 4. Precisão | Reranker, um modelo que reordena os resultados | A memória certa aparece entre as 20 primeiras, mas fora das 5 |
| 5. Conexões | Ligações entre pessoas, peças e projetos | Perguntas que cruzam vários projetos falham |
| 6. Vários aparelhos | PostgreSQL com pgvector no seu servidor EasyPanel | Você quer usar no celular ou em outro cômodo |

Trocar de embedding ou de banco não perde nada: o texto original é a fonte, e os vetores podem ser recriados.

## Como saber se funciona

Uma prova de 30 perguntas suas roda a cada mudança. Estas são as metas iniciais:

- **Lembrar:** a memória certa está entre as 5 primeiras em pelo menos 18 de 20 perguntas.
- **Não inventar:** ele diz que não sabe em pelo menos 4 de 5 perguntas sem resposta na memória.
- **Atualizar:** ele usa a informação nova em 5 de 5 casos em que algo mudou.
- **Velocidade:** a busca rápida leva até 200 ms no seu PC.

## Privacidade e cópia de segurança

- O banco fica em uma pasta local, fora do OneDrive, porque sincronizar um banco aberto pode corrompê-lo.
- Uma cópia criptografada por dia vai para o OneDrive e é apagada depois de 30 dias.
- Os embeddings são feitos no PC. Para a API do Claude vão os trechos lembrados na pergunta e, no fim, o texto da conversa para o Organizador.
- Senhas, chaves e documentos não são guardados. Um filtro bloqueia padrões conhecidos, mas evite ditar esse tipo de dado.
- Uma tela simples mostra tudo o que ele sabe, com botões para corrigir e apagar.

## Fontes

- [MemDelta: comparação controlada de memórias](https://arxiv.org/pdf/2606.29914)
- [MemX: memória local para assistentes](https://arxiv.org/pdf/2603.16171)
- [LongMemEval](https://arxiv.org/pdf/2410.10813)
- [MTEB-BR: embeddings em português do Brasil](https://arxiv.org/pdf/2607.04581)
- [SQLite is Enough](https://arxiv.org/pdf/2608.24060)
- [Ferramenta de memória do Claude](https://platform.claude.com/docs/en/agents-and-tools/tool-use/memory-tool)
