from datetime import datetime

import pytest

from barbearia.agenda import Agenda
from barbearia.config import BusinessConfig
from barbearia.knowledge import KnowledgeBase


@pytest.fixture(scope="session")
def config() -> BusinessConfig:
    return BusinessConfig.load()


@pytest.fixture
def clock(config):
    """Relógio parado numa terça-feira, 15/12/2026, às 10h10 (horário de Brasília)."""
    fixed = datetime(2026, 12, 15, 10, 10, tzinfo=config.timezone)
    return lambda: fixed


@pytest.fixture
def agenda(config, clock):
    a = Agenda(":memory:", config, clock=clock)
    yield a
    a.close()


@pytest.fixture(scope="session")
def knowledge(config) -> KnowledgeBase:
    return KnowledgeBase.from_directory(config)
