"""Cliente do modelo de linguagem.

Usa o SDK da OpenAI apontando para qualquer API compatível (Gemini, OpenAI, Groq,
OpenRouter, Ollama...). Trocar de provedor é só mudar LLM_BASE_URL e LLM_MODEL.

O resto do projeto conversa com a interface `LLM`, e não com o SDK. Assim os testes
usam um modelo falso, sem gastar chamada de API.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON em texto, do jeito que o modelo devolveu


@dataclass(frozen=True)
class LLMReply:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    # A mensagem do assistente exatamente como veio da API. Ela precisa voltar inteira
    # na próxima chamada: o Gemini, por exemplo, manda uma "assinatura" junto das
    # chamadas de ferramenta e recusa a conversa (erro 400) se ela sumir.
    raw_message: dict[str, Any] | None = None


class LLM(Protocol):
    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        tool_choice: str = "auto",
    ) -> LLMReply: ...


class OpenAICompatibleLLM:
    def __init__(self, api_key: str, base_url: str, model: str, temperature: float = 0.3,
                 timeout_seconds: float = 30):
        from openai import AsyncOpenAI

        # Timeout curto: o bot atende uma mensagem por vez, e uma chamada travada
        # não pode congelar o atendimento de todo mundo.
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url,
                                   timeout=timeout_seconds, max_retries=1)
        self._model = model
        self._temperature = temperature

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        tool_choice: str = "auto",
    ) -> LLMReply:
        kwargs: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": self._temperature,
        }
        if tools:  # alguns provedores recusam "tools": null, então só manda se houver
            kwargs["tools"] = tools
            kwargs["tool_choice"] = tool_choice
        response = await self._client.chat.completions.create(**kwargs)
        return to_reply(response.choices[0].message)


def to_reply(message: Any) -> LLMReply:
    """Converte a mensagem do SDK, guardando também a versão crua (com campos extras)."""
    calls = [
        ToolCall(id=c.id, name=c.function.name, arguments=c.function.arguments or "{}")
        for c in (message.tool_calls or [])
        if getattr(c, "function", None) is not None
    ]
    raw = message.model_dump(exclude_none=True)
    raw.setdefault("content", None)
    return LLMReply(content=message.content, tool_calls=calls, raw_message=raw)
