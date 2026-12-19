"""Configuração do projeto.

Duas fontes:
- `Settings`: segredos e ajustes de execução, lidos do ambiente (.env).
- `BusinessConfig`: dados do negócio (horários, serviços, preços), lidos de data/barbearia.json.
  É a fonte única desses dados: a agenda usa as durações e a base de conhecimento
  gera o texto de preços e horários a partir daqui, então os dois nunca discordam.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"

# Chave do dia da semana no JSON, na ordem de date.weekday() (0 = segunda).
WEEKDAY_KEYS = ["segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo"]
WEEKDAY_NAMES = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
                 "sexta-feira", "sábado", "domingo"]

GEMINI_OPENAI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


class ConfigError(RuntimeError):
    """Configuração ausente ou inválida."""


@dataclass(frozen=True)
class Service:
    key: str
    name: str
    duration_minutes: int
    price: float


@dataclass(frozen=True)
class BusinessConfig:
    name: str
    timezone: ZoneInfo
    address: str
    human_contact: str
    slot_minutes: int
    max_days_ahead: int
    max_future_bookings: int
    min_cancel_hours: int
    opening_hours: dict[int, tuple[time, time] | None]  # weekday -> (abre, fecha)
    services: dict[str, Service]

    @classmethod
    def load(cls, path: Path | None = None) -> "BusinessConfig":
        path = path or DATA_DIR / "barbearia.json"
        raw = json.loads(Path(path).read_text(encoding="utf-8"))

        hours: dict[int, tuple[time, time] | None] = {}
        for weekday, key in enumerate(WEEKDAY_KEYS):
            value = raw["funcionamento"].get(key)
            if value is None:
                hours[weekday] = None
                continue
            opens, closes = (time.fromisoformat(v) for v in value)
            if opens >= closes:
                raise ConfigError(f"Horário inválido em '{key}': abre {opens}, fecha {closes}.")
            hours[weekday] = (opens, closes)

        slot = int(raw["intervalo_minutos"])
        services = {}
        for key, s in raw["servicos"].items():
            duration = int(s["duracao_minutos"])
            if duration <= 0 or duration % slot:
                raise ConfigError(
                    f"A duração de '{key}' ({duration} min) precisa ser múltipla de {slot} min."
                )
            services[key] = Service(key, s["nome"], duration, float(s["preco"]))

        return cls(
            name=raw["nome"],
            timezone=ZoneInfo(raw["fuso_horario"]),
            address=raw["endereco"],
            human_contact=raw["whatsapp_humano"],
            slot_minutes=slot,
            max_days_ahead=int(raw["dias_maximos_antecedencia"]),
            max_future_bookings=int(raw["agendamentos_futuros_por_cliente"]),
            min_cancel_hours=int(raw.get("cancelamento_ate_horas_antes", 2)),
            opening_hours=hours,
            services=services,
        )


@dataclass(frozen=True)
class Settings:
    telegram_token: str | None
    llm_api_key: str
    llm_base_url: str
    llm_model: str
    db_path: Path

    @classmethod
    def from_env(cls, require_telegram: bool = True) -> "Settings":
        try:
            from dotenv import load_dotenv

            load_dotenv(ROOT_DIR / ".env")
        except ImportError:  # python-dotenv é opcional
            pass

        token = os.getenv("TELEGRAM_TOKEN")
        api_key = os.getenv("LLM_API_KEY")
        missing = []
        if require_telegram and not token:
            missing.append("TELEGRAM_TOKEN")
        if not api_key:
            missing.append("LLM_API_KEY")
        if missing:
            raise ConfigError(
                "Faltam variáveis de ambiente: " + ", ".join(missing)
                + ". Copie o .env.example para .env e preencha."
            )

        return cls(
            telegram_token=token,
            llm_api_key=api_key,
            llm_base_url=os.getenv("LLM_BASE_URL", GEMINI_OPENAI_URL),
            llm_model=os.getenv("LLM_MODEL", "gemini-3.1-flash-lite"),
            db_path=Path(os.getenv("DB_PATH", str(DATA_DIR / "agenda.db"))),
        )
