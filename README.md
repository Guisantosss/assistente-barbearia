# Assistente de barbearia com IA

Atendente virtual no Telegram para uma barbearia: tira dúvidas sobre preços, horários e regras, e **marca, consulta e cancela horários sozinho**, conversando em linguagem natural.

A barbearia (Corte Fino) é fictícia. O projeto mostra, num problema real de pequeno negócio, as três peças que aparecem em quase todo produto de IA hoje:

- **API de modelo de linguagem** para entender e responder o cliente;
- **RAG** (geração aumentada por recuperação): o modelo responde com base nos documentos da barbearia, e não no que "acha";
- **Function calling**: o modelo aciona ferramentas de verdade (consultar agenda, agendar, cancelar), e o código valida cada pedido.

## Funcionando no Telegram

Conversa real com o bot rodando com o Gemini (`gemini-3.1-flash-lite`). O cliente pergunta o preço, consulta os horários livres, agenda e tira uma dúvida, e depois cancela, tudo em linguagem natural.

<p>
  <img src="docs/conversa-agendamento.png" alt="Conversa no Telegram: o cliente pergunta o preço do corte e barba, pede horários para terça à tarde, escolhe 15h no nome de Rafael, confirma o agendamento e pergunta se aceitam Pix" width="520">
</p>

<p>
  <img src="docs/conversa-cancelamento.png" alt="Conversa no Telegram: o cliente pede para cancelar, o bot mostra o agendamento de terça às 15h, pede confirmação e cancela" width="520">
</p>

O atendente confirma os dados antes de marcar e de cancelar. Os horários vêm da agenda de verdade, pela ferramenta `consultar_horarios`, e não da imaginação do modelo. O preço e a forma de pagamento vêm dos documentos da barbearia, pelo RAG.

## Como funciona

```mermaid
flowchart LR
    U[Cliente no Telegram] --> B[bot.py]
    B --> A[assistant.py]
    A -->|pergunta| K[knowledge.py<br/>busca BM25 nos documentos]
    K -->|trechos relevantes| A
    A -->|instruções + trechos + histórico| L[Modelo de linguagem<br/>API compatível com OpenAI]
    L -->|pede ferramenta| T[tools.py]
    T --> G[agenda.py<br/>regras + SQLite]
    G -->|resultado em JSON| L
    L -->|resposta final| A --> B --> U
```

A cada mensagem:

1. **Recuperação:** `knowledge.py` busca os 3 trechos mais relevantes nos documentos (`data/docs/*.md`) e nos dados do negócio (`data/barbearia.json`).
2. **Geração:** o modelo recebe as instruções, a data de hoje, esses trechos e o histórico da conversa.
3. **Ferramentas:** se precisar, o modelo chama `consultar_horarios`, `agendar`, `meus_agendamentos` ou `cancelar_agendamento`. O código executa, valida e devolve o resultado. Isso se repete até ele responder em texto (no máximo 5 rodadas, para não entrar em loop).

## Decisões de projeto

- **As regras ficam no código, não no prompt.** O modelo só *pede* um horário. Quem decide se pode é a `Agenda`: expediente, horário já passado, conflito com outro cliente, limite de agendamentos por pessoa, cancelamento só até 2 horas antes. Um erro do modelo nunca vira um horário marcado errado.
- **Fonte única dos dados do negócio.** Preços, durações e horário de funcionamento ficam só no `barbearia.json`. A agenda usa as durações, e a base de conhecimento gera o texto de preços a partir dele. Mudou o preço, muda nos dois.
- **BM25 em vez de embeddings.** Com poucas dezenas de trechos, uma busca por palavras-chave roda local, sem custo e sem baixar modelo. Ela tem sinônimos e um stemming simples para português ("quanto custa" encontra "preço"). Trocar por embeddings é implementar outra classe com o mesmo `search`.
- **Qualquer provedor de modelo.** O cliente usa o SDK da OpenAI com URL configurável, então funciona com Gemini (tem plano gratuito), OpenAI, Groq ou Ollama rodando local, só mudando o `.env`.
- **Sem conflito de horário.** O agendamento roda dentro de uma transação `BEGIN IMMEDIATE` no SQLite: dois clientes não ficam com o mesmo horário.
- **Privacidade.** O bot só atende em conversa privada, e o cliente é identificado pelo id de usuário que o próprio Telegram manda, nunca por algo que o modelo escreve. Assim, nem um texto malicioso faz o modelo mexer no horário de outra pessoa. Pedir o cancelamento de um horário alheio dá a mesma resposta de "não encontrado", sem revelar que ele existe.
- **Mensagem do modelo devolvida inteira.** Nas chamadas de ferramenta, a resposta do modelo volta para a API exatamente como chegou. O Gemini manda uma assinatura junto e recusa a conversa (erro 400) se ela some no caminho.
- **Proteção de custo e de travamento.** Limite de 30 mensagens por hora por cliente, mensagens cortadas em 1.000 caracteres e timeout de 30 segundos na API. Se as rodadas de ferramenta acabarem, o modelo ainda é chamado uma última vez, sem ferramentas, para o cliente nunca ler "deu erro" com o horário já marcado.
- **Testável sem API.** O resto do código fala com uma interface `LLM`. Nos testes entra um modelo falso com respostas programadas, então a suíte roda em menos de um segundo e não gasta crédito.

## Rodando

Precisa de Python 3.11 ou mais novo.

```bash
git clone https://github.com/Guisantosss/assistente-barbearia.git
cd assistente-barbearia
python -m venv .venv
source .venv/bin/activate        # no Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # no Windows: copy .env.example .env
```

Preencha o `.env`:

- `TELEGRAM_TOKEN`: crie um bot no [@BotFather](https://t.me/BotFather) com `/newbot`.
- `LLM_API_KEY`: para o Gemini, gere uma chave grátis no [Google AI Studio](https://aistudio.google.com/apikey).
- `LLM_MODEL`: o modelo do provedor escolhido. O exemplo já vem com o `gemini-3.1-flash-lite`. Se trocar, o novo modelo precisa suportar function calling.

Depois:

```bash
python -m barbearia              # sobe o bot no Telegram
python -m barbearia --terminal   # conversa direto no terminal, sem Telegram
```

No Telegram: `/start` apresenta o atendente e `/limpar` começa uma conversa nova.

### Adaptando para outro negócio

Troque o `data/barbearia.json` (nome, horários, serviços e preços) e os textos em `data/docs/`. Cada seção `##` de um Markdown vira um trecho da base de conhecimento. Não precisa mexer no código.

## Testes

```bash
pytest -v
```

São 55 testes, que cobrem as regras da agenda, a qualidade da busca, o fluxo do atendente com o modelo falso e as proteções do bot. Eles também rodam no GitHub Actions a cada push.

## Estrutura

```
barbearia/
  __main__.py   ponto de entrada (Telegram ou terminal)
  bot.py        canal Telegram
  assistant.py  orquestra RAG, histórico e ferramentas
  llm.py        cliente do modelo (qualquer API compatível com OpenAI)
  knowledge.py  base de conhecimento e busca BM25
  tools.py      ferramentas que o modelo pode chamar
  agenda.py     regras de agendamento e SQLite
  config.py     configuração (.env e barbearia.json)
data/
  barbearia.json  horários, serviços e preços
  docs/           políticas, serviços e informações gerais
tests/
```

## Próximos passos

- [ ] Canal de WhatsApp pela API oficial da Meta (Cloud API)
- [ ] Lembrete automático um dia antes do horário
- [ ] Mais de um barbeiro, com agenda separada
- [ ] Busca por embeddings e comparação com o BM25
- [ ] Histórico da conversa persistido no banco (hoje fica em memória)

## Licença

MIT. Feito por [Guilherme Santos](https://github.com/Guisantosss).
