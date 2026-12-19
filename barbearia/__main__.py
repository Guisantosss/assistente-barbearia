"""Ponto de entrada.

    python -m barbearia             roda o bot no Telegram
    python -m barbearia --terminal  conversa com o atendente aqui no terminal (sem Telegram)
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from .agenda import Agenda
from .assistant import Assistant
from .config import BusinessConfig, ConfigError, Settings
from .knowledge import KnowledgeBase
from .llm import OpenAICompatibleLLM


def build_assistant(settings: Settings) -> Assistant:
    config = BusinessConfig.load()
    return Assistant(
        llm=OpenAICompatibleLLM(settings.llm_api_key, settings.llm_base_url, settings.llm_model),
        knowledge=KnowledgeBase.from_directory(config),
        agenda=Agenda(settings.db_path, config),
    )


async def terminal_chat(assistant: Assistant) -> None:
    print(f"Atendente da {assistant.config.name}. Digite 'sair' para encerrar.\n")
    chat_id = 0  # um "cliente" fixo para o modo terminal
    while True:
        try:
            text = input("Você: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if text.lower() in {"sair", "exit", "quit"}:
            break
        if not text:
            continue
        try:
            answer = await assistant.reply(chat_id, text, "Cliente")
        except Exception as error:  # ex.: chave errada ou modelo inexistente
            answer = f"[erro ao chamar o modelo: {error}]"
        print(f"Atendente: {answer}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Atendente virtual de barbearia.")
    parser.add_argument("--terminal", action="store_true",
                        help="conversa no terminal em vez do Telegram")
    args = parser.parse_args()

    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    try:
        settings = Settings.from_env(require_telegram=not args.terminal)
    except ConfigError as error:
        sys.exit(f"Erro de configuração: {error}")

    assistant = build_assistant(settings)
    if args.terminal:
        logging.getLogger().setLevel(logging.WARNING)
        asyncio.run(terminal_chat(assistant))
        return

    from .bot import build_application

    app = build_application(settings.telegram_token, assistant)
    logging.info("Bot no ar. Ctrl+C para parar.")
    app.run_polling(allowed_updates=["message"])


if __name__ == "__main__":
    main()
