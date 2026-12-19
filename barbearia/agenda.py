"""Agenda da barbearia, guardada em SQLite.

Regras de negócio ficam todas aqui, e não no modelo de IA: o modelo só pede
"agenda corte sexta às 15h" e esta classe decide se pode. Assim um erro do modelo
nunca vira um horário marcado fora do expediente ou em cima de outro cliente.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .config import BusinessConfig, Service


class BookingError(Exception):
    """Pedido de agendamento recusado. A mensagem é mostrada ao cliente."""


@dataclass(frozen=True)
class Booking:
    id: int
    chat_id: int
    customer_name: str
    service: str
    start: datetime
    end: datetime


SCHEMA = """
CREATE TABLE IF NOT EXISTS bookings (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id       INTEGER NOT NULL,
    customer_name TEXT    NOT NULL,
    service       TEXT    NOT NULL,
    start_at      TEXT    NOT NULL,  -- horário local, ISO 8601
    end_at        TEXT    NOT NULL,
    status        TEXT    NOT NULL DEFAULT 'ativo',  -- 'ativo' ou 'cancelado'
    created_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bookings_start ON bookings (start_at, status);
CREATE INDEX IF NOT EXISTS idx_bookings_chat ON bookings (chat_id, status);
"""


class Agenda:
    def __init__(
        self,
        db_path: Path | str,
        config: BusinessConfig,
        clock: Callable[[], datetime] | None = None,
    ):
        self.config = config
        # O relógio é injetável para os testes poderem "parar o tempo".
        self._clock = clock or (lambda: datetime.now(config.timezone))
        if str(db_path) != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), isolation_level=None, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)

    # ---------- utilidades ----------

    def now(self) -> datetime:
        """Agora, no fuso da barbearia, sem tzinfo (tudo no banco é horário local)."""
        return self._clock().astimezone(self.config.timezone).replace(tzinfo=None, microsecond=0)

    def service(self, key: str) -> Service:
        key = (key or "").strip().lower()
        if key not in self.config.services:
            options = ", ".join(self.config.services)
            raise BookingError(f"Não conheço o serviço '{key}'. Opções: {options}.")
        return self.config.services[key]

    @staticmethod
    def parse_date(value: str) -> date:
        try:
            return date.fromisoformat(value.strip())
        except (ValueError, AttributeError):
            raise BookingError(f"Data inválida: '{value}'. Use o formato AAAA-MM-DD.") from None

    @staticmethod
    def parse_time(value: str) -> time:
        try:
            parsed = time.fromisoformat(value.strip())
        except (ValueError, AttributeError):
            parsed = None
        # Hora com fuso ("15:00-03:00") é recusada: tudo aqui é no horário da barbearia.
        if parsed is None or parsed.tzinfo is not None:
            raise BookingError(f"Hora inválida: '{value}'. Use o formato HH:MM.")
        return parsed

    def _check_day(self, day: date) -> tuple[time, time]:
        today = self.now().date()
        if day < today:
            raise BookingError("Essa data já passou.")
        if day > today + timedelta(days=self.config.max_days_ahead):
            raise BookingError(
                f"Só agendamos até {self.config.max_days_ahead} dias de antecedência."
            )
        hours = self.config.opening_hours[day.weekday()]
        if hours is None:
            raise BookingError("A barbearia não abre nesse dia.")
        return hours

    def _busy(self, day: date) -> list[tuple[datetime, datetime]]:
        start = datetime.combine(day, time.min).isoformat()
        end = datetime.combine(day + timedelta(days=1), time.min).isoformat()
        rows = self._conn.execute(
            "SELECT start_at, end_at FROM bookings "
            "WHERE status = 'ativo' AND start_at >= ? AND start_at < ?",
            (start, end),
        ).fetchall()
        return [(datetime.fromisoformat(r["start_at"]), datetime.fromisoformat(r["end_at"]))
                for r in rows]

    @staticmethod
    def _overlaps(start: datetime, end: datetime, busy: list[tuple[datetime, datetime]]) -> bool:
        return any(start < b_end and b_start < end for b_start, b_end in busy)

    # ---------- consultas ----------

    def free_slots(self, day: date, service_key: str) -> list[str]:
        """Horários de início livres para o serviço no dia, como 'HH:MM'."""
        service = self.service(service_key)
        opens, closes = self._check_day(day)
        duration = timedelta(minutes=service.duration_minutes)
        step = timedelta(minutes=self.config.slot_minutes)
        busy = self._busy(day)
        now = self.now()

        slots = []
        current = datetime.combine(day, opens)
        last_start = datetime.combine(day, closes) - duration
        while current <= last_start:
            if current > now and not self._overlaps(current, current + duration, busy):
                slots.append(current.strftime("%H:%M"))
            current += step
        return slots

    def upcoming(self, chat_id: int) -> list[Booking]:
        rows = self._conn.execute(
            "SELECT * FROM bookings WHERE chat_id = ? AND status = 'ativo' AND start_at > ? "
            "ORDER BY start_at",
            (chat_id, self.now().isoformat()),
        ).fetchall()
        return [self._row_to_booking(r) for r in rows]

    # ---------- alterações ----------

    def book(self, chat_id: int, customer_name: str, service_key: str,
             day: date, start_time: time) -> Booking:
        service = self.service(service_key)
        name = (customer_name or "").strip()
        if not name:
            raise BookingError("Preciso do nome do cliente para agendar.")
        opens, closes = self._check_day(day)

        start = datetime.combine(day, start_time.replace(second=0, microsecond=0))
        end = start + timedelta(minutes=service.duration_minutes)
        if start <= self.now():
            raise BookingError("Esse horário já passou.")
        if start.time() < opens or end.time() > closes or end.date() != day:
            raise BookingError(
                f"Nesse dia atendemos das {opens:%H:%M} às {closes:%H:%M}, "
                f"e o serviço leva {service.duration_minutes} minutos."
            )
        minutes_from_open = (start - datetime.combine(day, opens)).seconds // 60
        if minutes_from_open % self.config.slot_minutes:
            raise BookingError(
                f"Os horários começam a cada {self.config.slot_minutes} minutos "
                f"a partir das {opens:%H:%M}."
            )

        # BEGIN IMMEDIATE trava a escrita: duas pessoas não pegam o mesmo horário.
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            if len(self.upcoming(chat_id)) >= self.config.max_future_bookings:
                raise BookingError(
                    f"Você já tem {self.config.max_future_bookings} horários marcados. "
                    "Cancele um antes de marcar outro."
                )
            if self._overlaps(start, end, self._busy(day)):
                raise BookingError("Esse horário acabou de ser ocupado. Escolha outro.")
            cursor = self._conn.execute(
                "INSERT INTO bookings (chat_id, customer_name, service, start_at, end_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (chat_id, name, service.key, start.isoformat(), end.isoformat(),
                 self.now().isoformat()),
            )
            self._conn.execute("COMMIT")
        except Exception:
            self._conn.execute("ROLLBACK")
            raise
        return Booking(cursor.lastrowid, chat_id, name, service.key, start, end)

    def cancel(self, chat_id: int, booking_id: int) -> Booking:
        row = self._conn.execute(
            "SELECT * FROM bookings WHERE id = ? AND chat_id = ? AND status = 'ativo'",
            (booking_id, chat_id),
        ).fetchone()
        # Mesmo erro para "não existe" e "é de outra pessoa": não vaza dado de terceiros.
        if row is None:
            raise BookingError(f"Não achei um agendamento seu com o número {booking_id}.")
        booking = self._row_to_booking(row)
        if booking.start <= self.now():
            raise BookingError("Esse horário já começou ou já passou.")
        hours = self.config.min_cancel_hours
        if booking.start - self.now() < timedelta(hours=hours):
            raise BookingError(
                f"Pelo assistente, dá para cancelar até {hours} horas antes. "
                f"Fale com a equipe pelo WhatsApp: {self.config.human_contact}."
            )
        self._conn.execute("UPDATE bookings SET status = 'cancelado' WHERE id = ?", (booking_id,))
        return booking

    @staticmethod
    def _row_to_booking(row: sqlite3.Row) -> Booking:
        return Booking(
            id=row["id"],
            chat_id=row["chat_id"],
            customer_name=row["customer_name"],
            service=row["service"],
            start=datetime.fromisoformat(row["start_at"]),
            end=datetime.fromisoformat(row["end_at"]),
        )

    def close(self) -> None:
        self._conn.close()
