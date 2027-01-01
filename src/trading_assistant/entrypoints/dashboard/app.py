"""Tableau de bord : cinq vues, en lecture seule. Aucun bouton n'écrit quoi que ce soit.

Un texte venu d'ailleurs (actualité, agent, nom d'instrument) passe par `st.text`, un tableau ou
`escape` : jamais interprété comme du Markdown ou du HTML.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Protocol

import streamlit as st
import structlog
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from trading_assistant.decision.adapters.postgres import PostgresProposalStore
from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.dashboard.access import is_open
from trading_assistant.entrypoints.dashboard.analyses import analyses
from trading_assistant.entrypoints.dashboard.board import Board, Options
from trading_assistant.entrypoints.dashboard.overview import holdings, overview
from trading_assistant.entrypoints.dashboard.performances import performances
from trading_assistant.entrypoints.dashboard.proposals import proposals
from trading_assistant.entrypoints.dashboard.wording import (
    BLOCKERS,
    escape,
    moment,
)
from trading_assistant.shared.clock import Clock
from trading_assistant.shared.errors import AppError

logger = structlog.get_logger()


class OpensSessions(Protocol):
    def session(self) -> AbstractContextManager[Connection]: ...


def run(database: OpensSessions, clock: Clock, options: Options) -> None:
    st.set_page_config("Tableau de bord", page_icon=":material/monitoring:", layout="wide")
    if not is_open(clock, options.code):
        return
    try:
        with database.session() as connection:
            _page(connection, clock, options)
    except AppError as error:
        logger.warning("tableau de bord : refus", code=error.code)
        st.error(escape(str(error)))
    except DBAPIError as error:
        logger.error("tableau de bord : base", detail=type(error.orig).__name__)
        st.error("La base ne répond pas ou a refusé la lecture. Le détail est dans le journal.")


def _page(connection: Connection, clock: Clock, options: Options) -> None:
    st.title("Tableau de bord")
    portfolios = {p.name: p for p in wiring.executions_store(connection).portfolios()}
    if not portfolios:
        st.info("Aucun portefeuille. Importez d'abord votre export : docs/IMPORT_GUIDE.md.")
        return
    view = st.segmented_control(
        "Vue", list(_VIEWS), default=next(iter(_VIEWS)), required=True, key="view"
    )
    with st.expander("Portefeuille affiché", expanded=len(portfolios) > 1):
        name = st.selectbox("Portefeuille", list(portfolios), key="portfolio")
        simulated = st.toggle(
            "Ajouter mes ordres simulés", key="simulated", help="Le réel reste inchangé."
        )
    board = Board(connection, clock, options, portfolios[name], simulated=simulated)
    _situation(board)
    _VIEWS[view or next(iter(_VIEWS))](board)
    st.divider()
    st.caption(
        f"Affiché le {moment(clock.now())}. Lecture seule : rien ici n'approuve, ne modifie ni"
        " n'envoie un ordre."
    )


def _situation(board: Board) -> None:
    """Ce qui manque ou a vieilli, avant le moindre chiffre."""
    if PostgresProposalStore(board.connection).is_halted():
        st.error("Arrêt d'urgence actif : rien ne peut être proposé ni approuvé.")
    if board.simulated:
        st.info("Simulation : le portefeuille réel, plus vos ordres simulés.")
    imported = board.status.last_import_at
    if imported is not None:
        age = (board.clock.now() - imported).days
        since = "aujourd'hui" if age < 1 else f"il y a {age} jour{'s' * (age > 1)}"
        st.caption(f"Dernier import : {moment(imported)}, {since}.")
    warnings = [BLOCKERS[item.value] for item in board.status.blockers]
    if board.valuation.unpriced:
        names = ", ".join(sorted(map(board.name, board.valuation.unpriced)))
        warnings.append(f"sans cours, donc absent du total : {names}")
    for state, words in (("STALE", "cours ancien"), ("UNCERTAIN", "cours incertain")):
        found = {
            board.name(item.position.instrument.symbol)
            for item in board.valuation.positions
            if item.state.value == state
        }
        if found:
            warnings.append(f"{words} : {', '.join(sorted(found))}")
    if warnings:
        st.warning(
            "**À savoir avant de lire ces chiffres**\n\n"
            + "\n".join(f"- {escape(warning)}" for warning in warnings)
        )


_VIEWS: dict[str, Callable[[Board], None]] = {
    "Générale": overview,
    "Portefeuille": holdings,
    "Analyses": analyses,
    "Propositions": proposals,
    "Performances": performances,
}
