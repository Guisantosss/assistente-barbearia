from barbearia.bot import RateLimiter, split_message


def test_rate_limiter_blocks_after_limit_and_frees_after_window():
    now = [0.0]
    limiter = RateLimiter(limit=2, window_seconds=60, clock=lambda: now[0])
    assert limiter.allow(1) and limiter.allow(1)
    assert not limiter.allow(1)
    assert limiter.allow(2)  # outro cliente não é afetado
    now[0] = 61
    assert limiter.allow(1)


def test_split_message_respects_telegram_limit():
    parts = split_message("linha\n" * 1000, limit=100)
    assert all(len(p) <= 100 for p in parts)
    assert "".join(parts).count("linha") == 1000


def test_short_message_is_not_split():
    assert split_message("oi") == ["oi"]
