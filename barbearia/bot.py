"""Canal Telegram: recebe as mensagens e devolve a resposta do atendente."""

from __future__ import annotations

import logging
import time
from collections import defaultdict, deque

from telegram import Update
from telegram.constants import ChatAction, MessageLimit
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from .assistant import FALLBACK, Assistant

logger = logging.getLogger(__name__)

MAX_INPUT_CHARS = 1000         # mensagem maior que isso é cortada antes de ir ao modelo
MAX_MESSAGES_PER_HOUR = 30     # por cliente; protege a cota da API contra abuso


class RateLimiter:
    """Janela deslizante simples, em memória: no máximo N mensagens por hora por cliente."""

    def __init__(self, limit: int, window_seconds: float = 3600, clock=time.monotonic):
        self.limit = limit
        self.window = window_seconds
        self._clock = clock
        self._hits: dict[int, deque[float]] = defaultdict(deque)

    def allow(self, user_id: int) -> bool:
        now = self._clock()
        hits = self._hits[user_id]
        while hits and now - hits[0] > self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        return True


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
    limiter = RateLimiter(MAX_MESSAGES_PER_HOUR)
    # Só conversa privada: num grupo, um cliente veria e cancelaria o horário de outro.
    private = filters.ChatType.PRIVATE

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
        assistant.reset(update.effective_user.id)
        await update.message.reply_text("Pronto, comecei uma conversa nova.")

    async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = update.effective_user
        # O cliente é identificado pelo id do usuário no Telegram, que vem do servidor
        # do Telegram e não do texto: o modelo não tem como se passar por outra pessoa.
        if not limiter.allow(user.id):
            await update.message.reply_text(
                "Você mandou muitas mensagens em pouco tempo. Tente de novo daqui a pouco, "
                f"ou fale com a equipe pelo WhatsApp: {assistant.config.human_contact}."
            )
            return
        text = update.message.text[:MAX_INPUT_CHARS]
        try:
            await context.bot.send_chat_action(chat_id=update.effective_chat.id,
                                               action=ChatAction.TYPING)
            answer = await assistant.reply(user.id, text, user.first_name)
        except Exception:
            logger.exception("Erro ao responder o usuário %s", user.id)
            answer = FALLBACK.format(contact=assistant.config.human_contact)
        for part in split_message(answer):
            await update.message.reply_text(part)

    async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        logger.error("Erro não tratado no bot", exc_info=context.error)

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start, filters=private))
    app.add_handler(CommandHandler(["ajuda", "help"], help_command, filters=private))
    app.add_handler(CommandHandler("limpar", reset, filters=private))
    app.add_handler(MessageHandler(private & filters.TEXT & ~filters.COMMAND, on_message))
    app.add_error_handler(on_error)
    return app
