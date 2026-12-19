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


class LLM(Protocol):
    async def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> LLMReply: ...


class OpenAICompatibleLLM:
    def __init__(self, api_key: str, base_url: str, model: str, temperature: float = 0.3):
        from openai import AsyncOpenAI

        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url)
        self._model = model
        self._temperature = temperature

    async def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> LLMReply:
        kwargs: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": self._temperature,
        }
        if tools:  # alguns provedores recusam "tools": null, então só manda se houver
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        response = await self._client.chat.completions.create(**kwargs)
        message = response.choices[0].message
        calls = [
            ToolCall(id=c.id, name=c.function.name, arguments=c.function.arguments or "{}")
            for c in (message.tool_calls or [])
            if getattr(c, "function", None) is not None
        ]
        return LLMReply(content=message.content, tool_calls=calls)
