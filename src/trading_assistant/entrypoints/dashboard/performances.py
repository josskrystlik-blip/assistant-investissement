"""Vue performances : globale, par actif, repère et frais."""

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

import streamlit as st

from trading_assistant.entrypoints.dashboard import charts
from trading_assistant.entrypoints.dashboard.board import (
    NO_STRATEGY,
    PAST,
    Board,
    Row,
    amount,
    euro_cell,
    gain_cell,
    table,
    unavailable,
)
from trading_assistant.entrypoints.dashboard.wording import (
    DATA_STATES,
    SCOPES,
    day,
    escape,
    euros,
    number,
    percent,
)
from trading_assistant.market_data.adapters.postgres import PostgresMarketDataStore
from trading_assistant.market_data.domain.benchmark import compare
from trading_assistant.portfolio.domain.performance import Performance, Unavailable
from trading_assistant.shared.money import Money


def performances(board: Board) -> None:
    st.warning(PAST)
    found = {p.scope.value: p for p in board.reporting.performance(board.portfolio.name)}
    st.subheader("Performance globale")
    known = {name: item for name, item in found.items() if isinstance(item, Performance)}
    for name, item in found.items():
        if isinstance(item, Unavailable):
            unavailable(SCOPES[name], item)
    if known:
        table([_measures(SCOPES[name], item) for name, item in known.items()])
        st.caption(
            f"« Pondérée par le temps » neutralise vos versements : c'est elle qui se compare à un"
            f" indice. « Pondérée par les flux » et « par an » demandent un an. Le gain en"
            f" euros peut être négatif quand cette mesure est positive, si une baisse arrive après"
            f" un versement important. Sources : {board.source}, et cours de clôture."
        )
        _comparison(board, known)
    st.subheader("Par actif")
    _by_instrument(board)
    st.subheader("Par stratégie")
    st.info(NO_STRATEGY)
    st.subheader("Frais et coûts")
    _costs(board)


def _measures(label: str, item: Performance) -> Row:
    return {
        "Périmètre": label,
        "Du": day(item.start),
        "Au": day(item.end),
        "Gain ou perte": euros(item.gain, sign=True),
        "Pondérée par le temps": percent(item.time_weighted, sign=True),
        "Par an": _rate(item.annualised),
        "Pondérée par les flux": _rate(item.money_weighted),
        "Pire baisse": percent(item.max_drawdown),
        "Baisse en cours": percent(item.drawdown),
    }


def _rate(value: float | None) -> str:
    return "moins d'un an" if value is None else percent(value, sign=True)


def _comparison(board: Board, known: Mapping[str, Performance]) -> None:
    st.subheader("Comparaison avec un repère")
    store = PostgresMarketDataStore(board.connection)
    followed = store.series([listing.symbol for listing in store.listings()])
    symbols = sorted(followed, key=board.name)
    default = board.options.benchmark
    if default and default not in followed:
        st.warning(escape(f"Le repère réglé, {default}, n'a pas de cotation confirmée."))
    chosen = st.selectbox(
        "Instrument suivi qui sert de repère",
        symbols,
        index=symbols.index(default) if default in followed else None,
        placeholder="Aucun repère choisi",
        format_func=board.name,
        key="benchmark",
    )
    main = next(iter(known.values()))
    start, result = main.start, None
    if chosen is not None:
        followed_bars = followed[chosen].bars
        if followed_bars:
            # Les cours d'un repère commencent souvent après le premier virement.
            start = max(start, followed_bars[0].day)
        result = compare(followed[chosen], start, main.end) if start < main.end else None
        if result is None:
            start = main.start
            st.warning(
                "Ce repère n'a pas de cours jusqu'à la fin de la période : comparaison impossible."
            )
    # Chaque série part de 100, le portefeuille entier et le repère le même jour.
    series = {
        SCOPES[name]: [(d, float(level) * 100, _level(level)) for d, level in item.since(start)]
        for name, item in known.items()
    }
    if chosen is not None and result is not None:
        listing = followed[chosen].listing
        state = DATA_STATES[followed[chosen].state(board.clock.now().date()).value]
        mine = main.since(start)
        series["Repère"] = [(d, level * 100, _level(level)) for d, level in result.points]
        with st.container(horizontal=True):
            change = mine[-1][1] - 1 if mine else None
            st.metric("Votre portefeuille", percent(change, sign=True), border=True)
            st.metric("Repère", percent(result.change, sign=True), border=True)
        shorter = (
            f" Période raccourcie : le repère n'a aucun cours avant le {day(start)}."
            if start > main.start
            else ""
        )
        st.caption(
            escape(
                f"Du {day(start)} au {day(main.end)}.{shorter} Repère : {board.name(chosen)},"
                f" source {listing.provider}:{listing.provider_symbol}, {state}."
            )
            + " Ses dividendes ne sont pas comptés : un fonds qui les distribue paraît moins"
            " bon qu'il ne l'a été. Le portefeuille, lui, paie des frais et garde des"
            " liquidités."
        )
    charts.lines(series, "Évolution du portefeuille, des titres et du repère", unit="100 au départ")
    with st.expander("Voir les valeurs"):
        days: dict[Any, Row] = {}
        for label, values in series.items():
            for when, _, text in values:
                row = days.setdefault(when, {"Date": day(when), **dict.fromkeys(series, "")})
                row[label] = text
        table([days[when] for when in sorted(days, reverse=True)])


def _level(level: Decimal | float) -> str:
    return number(Decimal(str(level)) * 100, 1)


def _by_instrument(board: Board) -> None:
    found = board.reporting.results(board.portfolio.name)
    rows = sorted(
        found.instruments, key=lambda item: amount(item.total) or Decimal(0), reverse=True
    )
    drawn = [
        (item.instrument.name, float(item.total.amount), euros(item.total, sign=True))
        for item in rows
        if item.total is not None
    ]
    if drawn:
        charts.bars(_distinct(drawn), "Résultat total de chaque instrument, en euros")
    if not rows:
        st.caption("Aucun instrument.")
        return
    lines: list[Row] = [
        {
            "Nom": item.instrument.name,
            "Résultat total": amount(item.total),
            "Latent": amount(item.unrealised),
            "Réalisé": amount(item.realised),
            "Revenus nets": amount(item.income),
            "Dont frais et taxes": amount(item.costs),
            "Détenu": "oui" if item.is_held else "non",
            "Code": item.instrument.symbol,
        }
        for item in rows
    ]
    money = ("Résultat total", "Latent", "Réalisé", "Revenus nets")
    table(lines, dict.fromkeys(money, gain_cell) | {"Dont frais et taxes": euro_cell})
    st.caption(
        f"Depuis le premier mouvement. À ajouter : {euros(found.other, sign=True)} d'intérêts et de"
        f" frais qui ne concernent aucun titre. Sources : {board.source}, et cours de clôture."
    )


def _distinct(rows: Sequence[tuple[str, float, str]]) -> list[tuple[str, float, str]]:
    """Deux instruments du même nom gardent chacun leur barre."""
    seen: dict[str, int] = {}
    found = []
    for name, length, text in rows:
        seen[name] = seen.get(name, 0) + 1
        found.append((name if seen[name] == 1 else f"{name} ({seen[name]})", length, text))
    return found


def _costs(board: Board) -> None:
    years = board.reporting.costs(board.portfolio.name)
    table(
        [
            {
                "Année": str(item.year),
                "Frais": euros(item.fees),
                "Taxes et impôts": euros(item.taxes),
                "Montant échangé": euros(item.traded),
                "Frais pour 100 € échangés": euros(
                    Money.rounded(item.fees.amount * 100 / item.traded.amount, "EUR")
                )
                if item.traded.amount
                else "sans objet",
            }
            for item in reversed(years)
        ]
    )
    ignored = sum(item.ignored for item in years)
    if ignored:
        st.warning(f"{ignored} mouvements dans une autre devise sont absents de ces sommes.")
    st.caption(
        f"Source : {board.source}. L'écart entre prix d'achat et de vente et les frais internes des"
        " fonds n'apparaissent pas dans l'export : ils ne sont pas comptés ici."
    )
