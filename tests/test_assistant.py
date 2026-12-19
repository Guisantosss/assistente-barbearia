"""Testes do fluxo do atendente com um modelo falso (nenhuma chamada de API real)."""

import json

from barbearia.assistant import Assistant
from barbearia.llm import LLMReply, ToolCall
from barbearia.tools import run_tool


class FakeLLM:
    """Devolve respostas pré-programadas e guarda o que recebeu."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def complete(self, messages, tools):
        self.calls.append([dict(m) for m in messages])
        return self.replies.pop(0)


def call(name, **arguments):
    return ToolCall(id=f"call_{name}", name=name, arguments=json.dumps(arguments))


async def test_plain_answer_is_saved_in_history(agenda, knowledge):
    llm = FakeLLM([LLMReply("O corte custa R$ 45,00.")])
    bot = Assistant(llm, knowledge, agenda)

    answer = await bot.reply(1, "quanto custa o corte?")

    assert answer == "O corte custa R$ 45,00."
    assert list(bot._history[1]) == [
        {"role": "user", "content": "quanto custa o corte?"},
        {"role": "assistant", "content": "O corte custa R$ 45,00."},
    ]


async def test_relevant_knowledge_is_sent_to_the_model(agenda, knowledge):
    llm = FakeLLM([LLMReply("ok")])
    await Assistant(llm, knowledge, agenda).reply(1, "tem estacionamento?")
    context = llm.calls[0][1]["content"]
    assert "Estacionamento" in context


async def test_system_prompt_has_today_and_next_days(agenda, knowledge):
    llm = FakeLLM([LLMReply("ok")])
    await Assistant(llm, knowledge, agenda).reply(1, "oi")
    prompt = llm.calls[0][0]["content"]
    assert "terça-feira, 15/12/2026" in prompt
    assert "sexta-feira: 2026-12-18" in prompt


async def test_booking_through_tools(agenda, knowledge):
    llm = FakeLLM([
        LLMReply(None, [call("agendar", nome="Ana", servico="corte",
                             data="2026-12-16", hora="15:00")]),
        LLMReply("Prontinho, Ana! Corte marcado para quarta às 15h."),
    ])
    bot = Assistant(llm, knowledge, agenda)

    answer = await bot.reply(7, "ok, pode marcar")

    assert answer.startswith("Prontinho")
    booking = agenda.upcoming(7)[0]
    assert (booking.customer_name, booking.service) == ("Ana", "corte")
    # Na 2ª chamada o modelo recebeu o resultado da ferramenta.
    tool_message = llm.calls[1][-1]
    assert tool_message["role"] == "tool"
    assert json.loads(tool_message["content"])["ok"] is True
    # O histórico guarda só a conversa, sem as chamadas internas.
    assert [m["role"] for m in bot._history[7]] == ["user", "assistant"]


async def test_tool_error_is_returned_to_the_model(agenda, knowledge):
    llm = FakeLLM([
        LLMReply(None, [call("consultar_horarios", data="2026-12-21", servico="corte")]),
        LLMReply("Segunda a gente não abre."),
    ])
    await Assistant(llm, knowledge, agenda).reply(1, "tem horário segunda?")
    result = json.loads(llm.calls[1][-1]["content"])
    assert "não abre" in result["erro"]


async def test_tool_loop_limit_falls_back(agenda, knowledge):
    loop = LLMReply(None, [call("meus_agendamentos")])
    llm = FakeLLM([loop] * 3)
    bot = Assistant(llm, knowledge, agenda, max_tool_rounds=3)

    answer = await bot.reply(1, "meus horários")

    assert "WhatsApp" in answer
    assert len(llm.calls) == 3


def test_run_tool_rejects_malformed_json(agenda):
    result = json.loads(run_tool(agenda, 1, "agendar", "{nome: Ana"))
    assert "JSON" in result["erro"]


def test_run_tool_unknown_tool(agenda):
    result = json.loads(run_tool(agenda, 1, "apagar_tudo", "{}"))
    assert "desconhecida" in result["erro"]


def test_run_tool_lists_slots(agenda):
    result = json.loads(run_tool(agenda, 1, "consultar_horarios",
                                 json.dumps({"data": "2026-12-16", "servico": "barba"})))
    assert result["data"] == "quarta-feira, 16/12/2026"
    assert result["horarios_livres"][0] == "09:00"
