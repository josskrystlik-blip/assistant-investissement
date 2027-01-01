"""Accès du tableau de bord : code de l'utilisateur, et base en lecture seule."""

import hmac
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta

import streamlit as st
from sqlalchemy import Connection, Engine, text

from trading_assistant.shared.clock import Clock
from trading_assistant.shared.errors import AccessError

ROLE = "ta_read"
MIN_CODE = 24
OPEN_FOR = timedelta(hours=1)
_OPENED = "opened_at"


class Database:
    def __init__(self, engine: Engine) -> None:
        # Une seule photo de la base par affichage : deux chiffres ne peuvent pas se contredire.
        self._engine = engine.execution_options(
            postgresql_readonly=True, isolation_level="REPEATABLE READ"
        )

    @contextmanager
    def session(self) -> Iterator[Connection]:
        with self._engine.begin() as connection:
            # Lancé avec un compte plus puissant, le tableau de bord ne doit rien montrer.
            if connection.scalar(text("SELECT current_user")) != ROLE:
                raise AccessError("le tableau de bord n'utilise pas son compte SQL")
            yield connection


def is_open(clock: Clock, code: str) -> bool:
    """Demande le code. Les montants ne s'affichent pas à quiconque atteint cette adresse."""
    if len(code) < MIN_CODE:
        st.error("Code d'accès absent ou trop court. Lancez deploy/create-secrets.sh.")
        return False
    opened_at = st.session_state.get(_OPENED)
    if opened_at is not None and clock.now() - opened_at < OPEN_FOR:
        return True
    st.title("Tableau de bord")
    with st.form("access", border=False):
        typed = st.text_input("Code d'accès", type="password", autocomplete="current-password")
        sent = st.form_submit_button("Ouvrir", type="primary")
    st.caption("Ce code est sur votre ordinateur, dans le fichier deploy/secrets/dashboard_code.")
    if not sent:
        return False
    if not hmac.compare_digest(typed.strip().encode(), code.encode()):
        st.error("Code incorrect.")
        return False
    st.session_state[_OPENED] = clock.now()
    st.rerun()
