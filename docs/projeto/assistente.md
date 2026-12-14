# Assistente pessoal: projeto da primeira versão

Dec 8, 2026 · @Henrique

Um assistente geral que roda no seu PC, atende pelo nome, conversa por voz e organiza tudo em projetos. Eletrônica é o primeiro projeto, e é ele que leva aos braços mecânicos.

## O que a primeira versão faz

- **Atende pelo nome** e conversa em português, por voz.
- Trabalha por projetos: você diz qual quer continuar, e ele busca as memórias daquele projeto. Cada um tem seus próprios tópicos.
- **No projeto Eletrônica, ensina em lições curtas**, do LED ao primeiro servo, e lembra onde você parou.
- **No projeto Eletrônica, confere a montagem** por foto no fim de cada etapa, ou quando você pedir "dá uma olhada".
- **Tira dúvidas e pesquisa na internet** preços, peças e alternativas, com a fonte na tela.
- **Lembra das peças que você tem** e só sugere comprar o que falta.

## A tela

Toda a conversa é por voz. A tela é uma janela única, que também abre em tela cheia no monitor ou na TV.

- **Esfera no centro:** cresce e ondula com o volume e a frequência da voz, a sua e a dele. A cor mostra se ele está ouvindo, pensando ou falando.
- **Botões discretos nas laterais:** projetos, memórias, conversas, tarefas, rotinas, navegador, câmera e mudo. Nada específico de um assunto fica no menu.
- **Painel lateral:** quando ele precisa mostrar um site, vídeo ou foto, a esfera vai para o lado e o painel abre. Ele fecha quando você pede.
- **Legenda curta:** mostra o que ele entendeu, para você perceber erros na hora.

## Navegador próprio e isolamento

O assistente navega, lê, rola, abre e fecha páginas sozinho, em um navegador só dele.

1. **Cookies separados:** o navegador começa vazio e não usa o seu Chrome, seus logins nem seu histórico.
2. **Conta própria no Windows:** cookies separados não protegem os seus arquivos. Por isso, o assistente roda em uma conta comum do Windows, sem acesso à sua pasta de usuário. Outros discos, como D:, precisam ser bloqueados à parte. Se a conta separada der problema com microfone ou janela, a alternativa é uma máquina virtual.
3. **Só as ferramentas dele:** sem terminal, sem arquivos do PC e sem acesso a outros aparelhos da rede. Downloads ficam bloqueados na primeira versão.
4. **Páginas não mandam nele:** um site pode esconder instruções para enganar a IA. Texto de página é tratado como informação, e suas memórias nunca são digitadas em sites.
5. **Clique seu para ações sérias:** login, envio de formulário e publicação pedem um clique na tela. Voz não vale, porque um vídeo poderia dizer "confirmo". Compras ficam bloqueadas.

Isso reduz bastante o risco, mas não o zera. Não entre com contas pessoais ou de banco nesse navegador.

## O que fica para depois

- Vigiar a bancada o tempo todo e avisar sem você pedir. Entra quando a conferência por etapa estiver confiável.
- Controlar o ESP32, luzes e braços mecânicos.
- Comprar por você. Ele pesquisa, você decide.

## Equipe interna

Você fala só com o seu assistente. Quando o pedido é grande, ele passa a tarefa para uma equipe de agentes, que se organiza nos bastidores, e depois traz o resultado.

1. **Assistente:** entende o pedido, consulta a memória e escreve um resumo da tarefa.
2. **Coordenador:** divide o trabalho e escolhe quem faz cada parte.
3. **Especialistas:** cada um tem contexto e conversa próprios. Pesquisador, programador e designer são exemplos.
4. **Revisor:** confere antes de entregar.
5. **Assistente:** apresenta o resultado, guarda no projeto e só interrompe você se faltar uma decisão.

O menu Tarefas mostra o andamento e a conversa dos bastidores. Pedidos simples ficam com o assistente, porque vários agentes gastam cerca de 15 vezes mais tokens que um chat.

### O motor da equipe

- **OpenBot em um contêiner (recomendado):** já tem agentes persistentes, filas, delegação e navegador. A API local dele recebe tarefas de outro programa.
- **Equipe própria com o Claude Agent SDK:** mais controle e menos peças, mas seria preciso construir filas, delegação e recuperação de falhas. É o plano B.
- **Transformar o OpenBot no assistente:** descartado. Ele é grande, muda quase todo dia, e o rosto, a voz e a memória precisam ser seus.

Cuidados com o OpenBot:

- **Acesso total:** os agentes podem rodar comandos e mexer em arquivos sem pedir confirmação. Por isso, ele só roda dentro do contêiner, sem nenhuma pasta do PC e com a rede de casa bloqueada.
- **Ponte estreita:** um programa pequeno dentro do contêiner aceita só três pedidos: enviar tarefa, ver andamento e buscar resultado. O assistente não controla o Docker.
- **Só o necessário:** a equipe recebe o resumo da tarefa, nunca a memória inteira. Arquivos prontos ficam em quarentena até você aprovar.
- **Conta e chave:** o contêiner pede uma conta OpenBot por e-mail. Os agentes usam uma chave de API separada, com limite de gasto próprio, e não o login do plano Max.
- **Licença:** é a PolyForm Noncommercial. Uso pessoal e hobby são permitidos; vender o assistente com ele dentro, não.
- **Teste antes:** uma tarefa pequena precisa confirmar a ponte, o bloqueio de rede no Windows e se o gasto sai dos créditos do Max.

## Rotinas e lembretes

Rotinas funcionam sem você estar conversando.

| Tipo | Exemplo | Usa IA? |
| --- | --- | --- |
| Lembrete | "Me lembra de treinar às 19:30" | Não na hora do aviso, então não falha por causa da API |
| Vigia | "Avisa se o preço baixar" | O mínimo possível, e só avisa se algo mudou |
| Tarefa | "Todo dia às 8, me dá um resumo" | Sim, feita pelo assistente ou pela equipe |

- **Aviso:** ele fala se você estiver por perto e fora do horário de silêncio. Senão, deixa na lista "Esperando você".
- **Limite de gasto:** rotinas podem usar até US$ 1 por dia no começo. Tarefas grandes da equipe têm um limite combinado antes de começar. Ao chegar no limite, só os lembretes continuam.
- **Falhas:** depois de três erros seguidos, a rotina pausa e avisa.
- **Sem ações sérias sozinho:** nada de login, envio, publicação ou compra em segundo plano. Ele prepara e espera o seu clique.
- **PC desligado:** as rotinas não rodam. Ao ligar, ele mostra os lembretes perdidos e refaz só o que ainda faz sentido. Para funcionar 24 horas, o agendador vai para o servidor EasyPanel e avisa no celular.

## Regras de segurança

A câmera pode errar, então ela nunca é a única proteção.

1. Toda conferência é feita com a energia desligada.
2. Se a foto não estiver clara, ele diz que não conseguiu ver e pede outra. Nunca chuta "está certo".
3. Antes de ligar, ele pede a medição com o multímetro nos pontos críticos, como curto entre positivo e GND.
4. As lições usam só 5 a 12 V. Rede elétrica e baterias de lítio soltas ficam de fora.

## Como funciona

| Parte | Onde roda | Escolha |
| --- | --- | --- |
| Ouvir o nome | PC | Detector de frase do Pipecat, que procura o nome no texto transcrito. Tecla de atalho como reserva |
| Transcrever a fala | PC (RX 9070 XT) | Whisper, pelo servidor local do whisper.cpp com Vulkan. O Whisper embutido no Pipecat só acelera em NVIDIA e Apple; na AMD ele usaria o processador |
| Pensar, ver e pesquisar | Nuvem | API do Claude, começando pelo Sonnet 5.5 |
| Falar | PC | Piper, com voz em português do Brasil |
| Lembrar projetos e memórias | PC | SQLite local, como no [projeto da memória](https://claude.ai/artifact/RUXzN6VvSeRDYDfnD8p722) |
| Programa que une tudo | PC (Windows) | Pipecat, em Python |
| Tela e esfera | PC (Windows) | Electron, ligado ao Pipecat por WebRTC local |
| Navegador do assistente | PC (Windows) | Área isolada dentro do Electron, com sessão própria. Precisa ser atualizado com frequência. Netflix e login do Google podem não funcionar |

O microfone fica ouvindo só no PC. Para a nuvem vão o texto do que você disse depois do nome, o contexto da lição e as fotos da bancada.

## Abordagens consideradas

- **Tudo local:** sem custo por uso e privado, mas enxerga e ensina pior.
- **Tudo na nuvem, com voz em tempo real:** conversa mais natural, porém costuma ser a mais cara e envia áudio e vídeo.
- **Híbrido (sua escolha):** voz no PC e raciocínio na nuvem. A resposta demora alguns segundos.

Para a base do programa:

- **Pipecat (sua escolha):** motor de voz aberto e bem mantido. O código próprio fica pequeno e aceita ESP32 e braços depois.
- **Partir de um Jarvis pronto:** funciona antes, mas traz muito código alheio e difícil de manter. Fica só como referência de aonde chegar.
- **Open-LLM-VTuber:** tem voz, câmera e avatar, mas é focado em personagem de companhia.

## Custo com o plano Max

O Max inclui US$ 100 por mês em créditos de API, que servem para programas próprios. Eles vencem a cada ciclo e não acumulam. Se acabarem, e você não tiver comprado créditos extras, o assistente para até o mês seguinte, sem cobrança no plano.

Minha estimativa é de 1 a 3 centavos de dólar por pergunta, com ou sem foto, e alguns centavos a mais quando há pesquisa. Isso dá milhares de perguntas por mês. O programa vai mostrar o gasto acumulado.

**Para ativar:** no navegador, abra claude.ai, vá em Configurações > Cobrança > Créditos de API e vincule uma organização do Claude Console. O plano precisa ter pelo menos 7 dias, e a organização vinculada não pode ser trocada por você depois.

**Chave de API:** fica no Gerenciador de Credenciais do Windows, e não na pasta do projeto, porque ela sincroniza com o OneDrive e pode ir para o GitHub.

## Ordem de construção

1. **Cérebro, testado por texto:** conversa, projetos, memória, pesquisa e foto da webcam. Ainda sem Pipecat.
2. **Tela e voz:** o Pipecat entra e liga Whisper, Claude e Piper. A esfera reage à voz. Você aperta uma tecla, fala e ele responde falando. Começa com um teste do Whisper na RX 9070 XT.
3. **Nome:** ele acorda quando você chama.
4. Lembretes e rotinas: avisos por voz, vigias e tarefas com hora marcada.
5. Navegador próprio: abre, lê, mostra e fecha páginas e vídeos, já isolado.
6. **Lições com conferência:** as cinco primeiras, do LED ao servo.
7. Equipe interna: teste do OpenBot no contêiner e, se passar, tarefas grandes feitas nos bastidores. O cérebro da etapa 1 já nasce preparado para isso.

Cada etapa já é útil sozinha. No fim da etapa 3, você já tem um assistente de voz com memória para usar no dia a dia.

## Como saber se deu certo

- Você completa as cinco lições guiado só por ele.
- Em 10 montagens com erro proposital e energia desligada, ele aponta o erro ou pede outra foto em pelo menos 8, e as outras são pegas pelo multímetro.
- A resposta falada começa em até 6 segundos, sem contar pesquisas.

## O que você precisa ter

- Microfone. Vamos testar o cancelamento de eco com caixas de som ou TV; se ele ouvir a própria voz ou o vídeo, um headset resolve.
- Webcam 1080p com foco ajustável, presa acima da bancada, e boa luz. O celular como webcam serve para começar.
- Kit básico com ESP32 e multímetro, só a partir da etapa 6.

## Falta você decidir

**O nome dele.** Três ou mais sílabas e um som pouco comum no dia a dia evitam que ele acorde sem querer. Não precisa treinar nada, mas o Whisper tem de escrever o nome sempre do mesmo jeito, então vamos testar com a sua voz. As etapas 1 e 2 não dependem disso.

## Fontes

- [Créditos de API para assinantes](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers)
- [Preços da API do Claude](https://docs.claude.com/en/docs/about-claude/pricing)

* [OpenBot, da Nightly Labs](https://github.com/nightly-labs/openbot)

- [OpenBot, recriação do Grok Bot](https://github.com/djimit/OpenBot)
- [Quando usar vários agentes](https://claude.com/resources/articles/building-multi-agent-systems-when-and-how-to-use-them)
- [Custo de vários agentes, segundo a Anthropic](https://www.constellationr.com/insights/news/anthropics-multi-agent-system-overview-must-read-cios)

* [Electron: sessões separadas](https://electronjs.org/docs/latest/api/session)
* [Riscos de IA no navegador](https://support.claude.com/en/articles/12902428)

- [Pipecat](https://github.com/pipecat-ai/pipecat)
- [Pipecat: detector de frase](https://docs.pipecat.ai/api-reference/server/utilities/turn-management/user-turn-strategies)
- [Pipecat: Whisper](https://docs.pipecat.ai/api-reference/server/services/stt/whisper)
