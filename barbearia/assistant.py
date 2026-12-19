"""O cérebro do atendente: junta histórico, base de conhecimento e ferramentas.

Fluxo de cada mensagem:
1. Busca na base de conhecimento os trechos ligados à pergunta (RAG).
2. Monta as mensagens: instruções + trechos + histórico + mensagem nova.
3. Chama o modelo. Se ele pedir ferramentas, executa e devolve o resultado,
   até ele responder em texto (com um limite de rodadas para não entrar em loop).
4. Guarda no histórico só a pergunta e a resposta final, sem as chamadas internas.
"""

from __future__ import annotations

import logging
from collections import defaultdict, deque
from datetime import timedelta
from typing import Any

from .agenda import Agenda
from .config import WEEKDAY_NAMES
from .knowledge import KnowledgeBase, money
from .llm import LLM, LLMReply
from .tools import run_tool, tool_schemas

logger = logging.getLogger(__name__)

FALLBACK = (
    "Desculpe, não consegui concluir agora. Pode tentar de novo em instantes? "
    "Se preferir, fale com a equipe pelo WhatsApp: {contact}."
)


class Assistant:
    def __init__(
        self,
        llm: LLM,
        knowledge: KnowledgeBase,
        agenda: Agenda,
        max_history_messages: int = 12,
        max_tool_rounds: int = 5,
    ):
        self.llm = llm
        self.knowledge = knowledge
        self.agenda = agenda
        self.config = agenda.config
        self.max_tool_rounds = max_tool_rounds
        self._tools = tool_schemas(list(self.config.services))
        self._history: dict[int, deque[dict[str, str]]] = defaultdict(
            lambda: deque(maxlen=max_history_messages)
        )

    def reset(self, chat_id: int) -> None:
        self._history.pop(chat_id, None)

    def system_prompt(self, user_name: str | None) -> str:
        now = self.agenda.now()
        next_days = "\n".join(
            f"- {WEEKDAY_NAMES[d.weekday()]}: {d.isoformat()}"
            for d in (now.date() + timedelta(days=i) for i in range(8))
        )
        services = "\n".join(
            f"- {s.key}: {s.name}, {money(s.price)}, {s.duration_minutes} min"
            for s in self.config.services.values()
        )
        name_line = f"O nome do cliente no Telegram é {user_name}." if user_name else ""
        return f"""Você é o atendente virtual da {self.config.name}. Responda em português do Brasil, \
de forma curta, simpática e direta, como numa conversa de WhatsApp.

Agora são {now:%H:%M} de {WEEKDAY_NAMES[now.weekday()]}, {now:%d/%m/%Y}.
Próximos dias, para converter "amanhã" ou "sexta" em data:
{next_days}

Serviços (código: nome, preço, duração):
{services}

Regras:
- Use só as informações deste texto, dos trechos da base de conhecimento e das ferramentas. \
Se não souber, diga que não sabe e indique o WhatsApp da equipe: {self.config.human_contact}.
- Nunca invente horário livre: consulte com a ferramenta consultar_horarios.
- Para agendar, você precisa de serviço, data, hora e nome. Pergunte o que faltar. \
Antes de chamar agendar, repita os dados e peça um "ok" do cliente.
- Só diga que o horário está marcado se a ferramenta agendar responder "ok": true. \
Se ela devolver "erro", explique o motivo e ofereça outros horários.
- Para cancelar, mostre os agendamentos com meus_agendamentos e confirme qual antes.
- Fale só de assuntos da barbearia. Recuse com educação pedidos fora disso.
{name_line}"""

    async def reply(self, chat_id: int, text: str, user_name: str | None = None) -> str:
        history = self._history[chat_id]

        # A pergunta anterior ajuda em mensagens curtas como "e quanto custa?".
        previous_user = next((m["content"] for m in reversed(history) if m["role"] == "user"), "")
        chunks = self.knowledge.search(f"{text} {previous_user}".strip(), k=3)

        # Uma única mensagem system: o Gemini só aproveita a última, e com duas o modelo
        # perdia as instruções, inclusive a data de hoje.
        system = (
            self.system_prompt(user_name)
            + "\n\nTrechos da base de conhecimento ligados à mensagem do cliente:\n\n"
            + self.knowledge.format(chunks)
        )
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            *history,
            {"role": "user", "content": text},
        ]

        answer = None
        for _ in range(self.max_tool_rounds):
            result = await self.llm.complete(messages, self._tools)
            if not result.tool_calls:
                answer = (result.content or "").strip()
                break
            self._run_tools(chat_id, result, messages)
        else:
            # Acabaram as rodadas. Uma ferramenta pode ter acabado de marcar ou cancelar
            # um horário, então pede ao modelo uma resposta final, sem novas ferramentas,
            # para o cliente não ler "deu erro" com o horário já marcado.
            logger.warning("Limite de %s rodadas de ferramentas atingido.", self.max_tool_rounds)
            result = await self.llm.complete(messages, self._tools, tool_choice="none")
            if not result.tool_calls:
                answer = (result.content or "").strip()

        if not answer:
            answer = FALLBACK.format(contact=self.config.human_contact)

        history.append({"role": "user", "content": text})
        history.append({"role": "assistant", "content": answer})
        return answer

    def _run_tools(self, chat_id: int, result: LLMReply, messages: list[dict[str, Any]]) -> None:
        """Executa as ferramentas pedidas e põe os resultados na conversa."""
        if result.raw_message is not None:
            messages.append(result.raw_message)  # inteira, com campos extras do provedor
        else:
            messages.append({
                "role": "assistant",
                "content": result.content,
                "tool_calls": [
                    {"id": c.id, "type": "function",
                     "function": {"name": c.name, "arguments": c.arguments}}
                    for c in result.tool_calls
                ],
            })
        for call in result.tool_calls:
            output = run_tool(self.agenda, chat_id, call.name, call.arguments)
            logger.debug("ferramenta %s(%s) -> %s", call.name, call.arguments, output)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": output})
