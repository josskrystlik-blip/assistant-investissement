"""Page exécutée par Streamlit à chaque affichage."""

import streamlit as st
from sqlalchemy import Engine, create_engine

from trading_assistant.entrypoints.dashboard.access import Database
from trading_assistant.entrypoints.dashboard.app import run
from trading_assistant.entrypoints.dashboard.board import Options
from trading_assistant.shared.clock import SystemClock
from trading_assistant.shared.config import Settings
from trading_assistant.shared.logging import configure_logging


def _close(started: tuple[Engine, Options]) -> None:
    started[0].dispose()


# Sans cette fermeture, vider le cache abandonnerait des connexions encore ouvertes.
@st.cache_resource(on_release=_close)
def _start() -> tuple[Engine, Options]:
    configure_logging()
    settings = Settings()
    engine = create_engine(settings.database_url(), hide_parameters=True, pool_pre_ping=True)
    return engine, Options(settings.dashboard_code(), settings.console_port, settings.benchmark)


_engine, _options = _start()
run(Database(_engine), SystemClock(), _options)
