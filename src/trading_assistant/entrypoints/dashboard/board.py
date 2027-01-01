"""Ce que les vues partagent : le portefeuille choisi, sa situation et les tableaux."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pandas as pd
import streamlit as st
from sqlalchemy import Connection

from trading_assistant.decision.adapters.postgres import PostgresProposalStore
from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.dashboard.wording import (
    UNKNOWN,
    escape,
    euros,
    moment,
    percent,
)
from trading_assistant.entrypoints.mcp.readings import Readings
from trading_assistant.portfolio.application.reporting import PortfolioReporting, Status
from trading_assistant.portfolio.domain.performance import Unavailable
from trading_assistant.portfolio.domain.valuation import Valuation
from trading_assistant.portfolio.ports import PortfolioRecord
from trading_assistant.shared.clock import Clock
from trading_assistant.shared.money import Money

PAST = "Résultats passés : ils ne garantissent rien pour l'avenir."
NO_STRATEGY = (
    "Aucune stratégie n'est encore configurée : elles arrivent avec le lot L10. Cette partie reste"
    " donc vide, plutôt que de montrer une estimation."
)

type Row = dict[str, object]


@dataclass(frozen=True, slots=True)
class Options:
    code: str
    console_port: int
    benchmark: str = ""


class Board:
    """Ce que les vues partagent : le portefeuille choisi et sa situation."""

    def __init__(
        self,
        connection: Connection,
        clock: Clock,
        options: Options,
        portfolio: PortfolioRecord,
        *,
        simulated: bool,
    ) -> None:
        self.connection = connection
        self.clock = clock
        self.options = options
        self.portfolio = portfolio
        self.simulated = simulated
        self.reporting: PortfolioReporting = wiring.reporting(connection, clock, paper=simulated)
        self.readings = Readings(connection, clock)
        self.valuation: Valuation = self.reporting.valuation(portfolio.name)
        self.status: Status = self.reporting.status(portfolio.name)
        self.names = PostgresProposalStore(connection).instrument_names()

    @property
    def source(self) -> str:
        origin = f"export Trade Republic du {moment(self.status.last_import_at)}"
        if self.simulated:
            origin += ", plus vos ordres simulés"
        return origin

    def name(self, symbol: str | None) -> str:
        return "" if symbol is None else self.names.get(symbol, symbol)


def table(
    rows: Sequence[Row],
    formats: Mapping[str, Callable[[Any], str]] | None = None,
    links: Sequence[str] = (),
) -> None:
    """Les nombres gardent leur valeur exacte pour le tri ; seul leur affichage est arrondi."""
    formats = formats or {}
    frame = pd.DataFrame(list(rows), dtype=object)
    style = frame.style.format(dict(formats), na_rep=UNKNOWN)
    columns: dict[str, Any] = {
        name: st.column_config.Column(alignment="right") for name in formats if name in frame
    }
    if "Nom" in frame:
        columns["Nom"] = st.column_config.Column(width="medium")
    columns |= {name: st.column_config.LinkColumn() for name in links}
    st.dataframe(style, hide_index=True, column_config=columns, placeholder=UNKNOWN)


def amount(money: Money | None) -> Decimal | None:
    return None if money is None else money.amount


def euro_cell(value: Decimal) -> str:
    return euros(Money.rounded(value, "EUR"))


def gain_cell(value: Decimal) -> str:
    return euros(Money.rounded(value, "EUR"), sign=True)


def change_cell(value: Decimal) -> str:
    return percent(value, sign=True)


def unavailable(what: str, found: Unavailable) -> None:
    st.warning(escape(f"{what} : non calculable ({' ; '.join(found.reasons)})."))
