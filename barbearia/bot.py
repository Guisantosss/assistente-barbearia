"""Canal Telegram: recebe as mensagens e devolve a resposta do atendente."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.constants import ChatAction, MessageLimit
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from .assistant import FALLBACK, Assistant

logger = logging.getLogger(__name__)


def split_message(text: str, limit: int = MessageLimit.MAX_TEXT_LENGTH) -> list[str]:
    """O Telegram aceita até 4096 caracteres por mensagem; quebra em pedaços se passar."""
    parts = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    parts.append(text)
    return parts


def build_application(token: str, assistant: Assistant) -> Application:
    name = assistant.config.name

    async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = update.effective_user
        first_name = user.first_name if user else ""
        await update.message.reply_text(
            f"Olá, {first_name}! Eu sou o atendente virtual da {name}.\n"
            "Posso tirar dúvidas sobre preços e horários e marcar, ver ou cancelar seu horário.\n"
            "É só escrever, por exemplo: \"tem horário pra corte sexta à tarde?\""
        )

    async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await update.message.reply_text(
            "Comandos:\n"
            "/start  apresentação\n"
            "/limpar  esquece a conversa e começa do zero\n\n"
            "No resto, é só conversar normalmente."
        )

    async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        assistant.reset(update.effective_chat.id)
        await update.message.reply_text("Pronto, comecei uma conversa nova.")

    async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = update.effective_chat.id
        user = update.effective_user
        await context.bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
        try:
            answer = await assistant.reply(
                chat_id, update.message.text, user.first_name if user else None
            )
        except Exception:
            logger.exception("Erro ao responder o chat %s", chat_id)
            answer = FALLBACK.format(contact=assistant.config.human_contact)
        for part in split_message(answer):
            await update.message.reply_text(part)

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("ajuda", help_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("limpar", reset))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))
    return app
