from datetime import date, time

import pytest

from barbearia.agenda import BookingError

TUESDAY = date(2026, 12, 15)    # "hoje" nos testes, 10h10
WEDNESDAY = date(2026, 12, 16)  # 09:00 às 19:00
MONDAY = date(2026, 12, 21)     # fechado


def test_free_slots_full_day(agenda):
    slots = agenda.free_slots(WEDNESDAY, "corte")
    assert slots[0] == "09:00"
    assert slots[-1] == "18:30"
    assert len(slots) == 20


def test_free_slots_today_skips_past_times(agenda):
    assert agenda.free_slots(TUESDAY, "corte")[0] == "10:30"


def test_long_service_must_end_before_closing(agenda):
    assert agenda.free_slots(WEDNESDAY, "corte_e_barba")[-1] == "18:00"


def test_closed_day(agenda):
    with pytest.raises(BookingError, match="não abre"):
        agenda.free_slots(MONDAY, "corte")


def test_past_date(agenda):
    with pytest.raises(BookingError, match="já passou"):
        agenda.free_slots(date(2026, 12, 14), "corte")


def test_too_far_ahead(agenda):
    with pytest.raises(BookingError, match="antecedência"):
        agenda.free_slots(date(2027, 3, 3), "corte")


def test_unknown_service(agenda):
    with pytest.raises(BookingError, match="Não conheço"):
        agenda.free_slots(WEDNESDAY, "luzes")


def test_booking_removes_slot(agenda):
    agenda.book(1, "Ana", "corte", WEDNESDAY, time(15, 0))
    assert "15:00" not in agenda.free_slots(WEDNESDAY, "corte")


def test_one_hour_service_blocks_two_slots(agenda):
    agenda.book(1, "Ana", "corte_e_barba", WEDNESDAY, time(15, 0))
    slots = agenda.free_slots(WEDNESDAY, "corte")
    assert "15:00" not in slots and "15:30" not in slots
    assert "16:00" in slots
    # Um combo começando 14:30 bateria no horário das 15:00.
    assert "14:30" not in agenda.free_slots(WEDNESDAY, "corte_e_barba")


def test_double_booking_rejected(agenda):
    agenda.book(1, "Ana", "corte", WEDNESDAY, time(15, 0))
    with pytest.raises(BookingError, match="ocupado"):
        agenda.book(2, "Bruno", "corte", WEDNESDAY, time(15, 0))


def test_booking_past_closing_rejected(agenda):
    with pytest.raises(BookingError, match="atendemos"):
        agenda.book(1, "Ana", "corte_e_barba", WEDNESDAY, time(18, 30))


def test_booking_before_opening_rejected(agenda):
    with pytest.raises(BookingError, match="atendemos"):
        agenda.book(1, "Ana", "corte", WEDNESDAY, time(8, 0))


def test_misaligned_time_rejected(agenda):
    with pytest.raises(BookingError, match="a cada 30 minutos"):
        agenda.book(1, "Ana", "corte", WEDNESDAY, time(9, 15))


def test_past_time_today_rejected(agenda):
    with pytest.raises(BookingError, match="já passou"):
        agenda.book(1, "Ana", "corte", TUESDAY, time(9, 30))


def test_name_required(agenda):
    with pytest.raises(BookingError, match="nome"):
        agenda.book(1, "  ", "corte", WEDNESDAY, time(9, 0))


def test_limit_of_future_bookings(agenda):
    for hour in (9, 10, 11):
        agenda.book(1, "Ana", "corte", WEDNESDAY, time(hour, 0))
    with pytest.raises(BookingError, match="já tem 3"):
        agenda.book(1, "Ana", "corte", WEDNESDAY, time(12, 0))


def test_upcoming_only_shows_own_bookings(agenda):
    agenda.book(1, "Ana", "corte", WEDNESDAY, time(9, 0))
    agenda.book(2, "Bruno", "barba", WEDNESDAY, time(10, 0))
    mine = agenda.upcoming(1)
    assert [b.customer_name for b in mine] == ["Ana"]


def test_cancel_frees_the_slot(agenda):
    booking = agenda.book(1, "Ana", "corte", WEDNESDAY, time(9, 0))
    agenda.cancel(1, booking.id)
    assert "09:00" in agenda.free_slots(WEDNESDAY, "corte")
    assert agenda.upcoming(1) == []


def test_cannot_cancel_someone_elses_booking(agenda):
    booking = agenda.book(1, "Ana", "corte", WEDNESDAY, time(9, 0))
    with pytest.raises(BookingError, match="Não achei"):
        agenda.cancel(2, booking.id)
    assert len(agenda.upcoming(1)) == 1


def test_cancel_less_than_two_hours_before_is_refused(agenda):
    soon = agenda.book(1, "Ana", "corte", TUESDAY, time(11, 30))   # daqui a 1h20
    later = agenda.book(1, "Ana", "corte", TUESDAY, time(12, 30))  # daqui a 2h20
    with pytest.raises(BookingError, match="2 horas antes"):
        agenda.cancel(1, soon.id)
    agenda.cancel(1, later.id)
    assert [b.id for b in agenda.upcoming(1)] == [soon.id]


def test_cancel_twice(agenda):
    booking = agenda.book(1, "Ana", "corte", WEDNESDAY, time(9, 0))
    agenda.cancel(1, booking.id)
    with pytest.raises(BookingError):
        agenda.cancel(1, booking.id)
