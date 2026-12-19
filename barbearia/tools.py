"""Ferramentas que o modelo pode chamar (function calling).

O modelo escolhe a ferramenta e os argumentos; quem executa e valida é o código.
Toda resposta volta como JSON, com {"erro": "..."} quando o pedido é recusado,
para o modelo explicar o motivo ao cliente em vez de inventar um sucesso.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from .agenda import Agenda, BookingError
from .config import WEEKDAY_NAMES

logger = logging.getLogger(__name__)


def tool_schemas(service_keys: list[str]) -> list[dict[str, Any]]:
    service_param = {
        "type": "string",
        "enum": service_keys,
        "description": "Código do serviço.",
    }
    date_param = {"type": "string", "description": "Data no formato AAAA-MM-DD."}
    return [
        {
            "type": "function",
            "function": {
                "name": "consultar_horarios",
                "description": "Lista os horários livres de um serviço em uma data.",
                "parameters": {
                    "type": "object",
                    "properties": {"data": date_param, "servico": service_param},
                    "required": ["data", "servico"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "agendar",
                "description": (
                    "Marca um horário. Só chame depois que o cliente confirmar "
                    "serviço, data, hora e nome."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "nome": {"type": "string", "description": "Nome do cliente."},
                        "servico": service_param,
                        "data": date_param,
                        "hora": {"type": "string", "description": "Hora de início, HH:MM."},
                    },
                    "required": ["nome", "servico", "data", "hora"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "meus_agendamentos",
                "description": "Lista os próximos horários marcados por este cliente.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "cancelar_agendamento",
                "description": (
                    "Cancela um horário deste cliente pelo número. "
                    "Confirme com o cliente antes de cancelar."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "numero": {"type": "integer", "description": "Número do agendamento."}
                    },
                    "required": ["numero"],
                },
            },
        },
    ]


def _describe(day) -> str:
    return f"{WEEKDAY_NAMES[day.weekday()]}, {day:%d/%m/%Y}"


def run_tool(agenda: Agenda, chat_id: int, name: str, raw_arguments: str) -> str:
    """Executa uma ferramenta e devolve o resultado em JSON (texto)."""
    try:
        args = json.loads(raw_arguments or "{}")
        if not isinstance(args, dict):
            raise ValueError
    except ValueError:
        return json.dumps({"erro": "Argumentos inválidos (JSON malformado)."}, ensure_ascii=False)

    try:
        if name == "consultar_horarios":
            day = agenda.parse_date(str(args.get("data", "")))
            slots = agenda.free_slots(day, str(args.get("servico", "")))
            result: dict[str, Any] = {"data": _describe(day), "horarios_livres": slots}
            if not slots:
                result["aviso"] = "Sem horários livres nesse dia para esse serviço."

        elif name == "agendar":
            day = agenda.parse_date(str(args.get("data", "")))
            start = agenda.parse_time(str(args.get("hora", "")))
            booking = agenda.book(chat_id, str(args.get("nome", "")),
                                  str(args.get("servico", "")), day, start)
            service = agenda.service(booking.service)
            result = {
                "ok": True,
                "numero": booking.id,
                "servico": service.name,
                "data": _describe(booking.start.date()),
                "hora": f"{booking.start:%H:%M}",
                "nome": booking.customer_name,
            }

        elif name == "meus_agendamentos":
            result = {
                "agendamentos": [
                    {
                        "numero": b.id,
                        "servico": agenda.service(b.service).name,
                        "data": _describe(b.start.date()),
                        "hora": f"{b.start:%H:%M}",
                    }
                    for b in agenda.upcoming(chat_id)
                ]
            }

        elif name == "cancelar_agendamento":
            try:
                number = int(args.get("numero"))
            except (TypeError, ValueError):
                raise BookingError("Número de agendamento inválido.") from None
            booking = agenda.cancel(chat_id, number)
            result = {
                "ok": True,
                "cancelado": number,
                "data": _describe(booking.start.date()),
                "hora": f"{booking.start:%H:%M}",
            }

        else:
            result = {"erro": f"Ferramenta desconhecida: {name}."}

    except BookingError as error:
        result = {"erro": str(error)}
    except Exception:  # argumento estranho do modelo não pode derrubar o atendimento
        logger.exception("Erro inesperado na ferramenta %s", name)
        result = {"erro": "Não consegui processar esse pedido. Confira os dados e tente de novo."}

    return json.dumps(result, ensure_ascii=False)
