"""Vue générale et vue portefeuille."""

from decimal import Decimal

import streamlit as st

from trading_assistant.entrypoints.dashboard import charts
from trading_assistant.entrypoints.dashboard.board import (
    PAST,
    Board,
    Row,
    amount,
    change_cell,
    euro_cell,
    gain_cell,
    table,
    unavailable,
)
from trading_assistant.entrypoints.dashboard.wording import (
    CLASSES,
    DATA_STATES,
    UNKNOWN,
    day,
    euros,
    number,
    percent,
)
from trading_assistant.portfolio.domain.performance import Performance, Unavailable
from trading_assistant.portfolio.domain.valuation import ValuedPosition
from trading_assistant.shared.money import Money


def overview(board: Board) -> None:
    valuation = board.valuation
    total = next(iter(board.reporting.performance(board.portfolio.name)))
    label = "Valeur totale" if valuation.is_complete else "Valeur connue, incomplète"
    with st.container(horizontal=True):
        st.metric(label, euros(valuation.total), border=True)
        st.metric("Liquidités", euros(valuation.cash), border=True)
        if isinstance(total, Performance):
            st.metric("Gain ou perte", euros(total.gain, sign=True), border=True)
            st.metric("Performance", percent(total.time_weighted, sign=True), border=True)
        else:
            st.metric("Performance", UNKNOWN, border=True)
    if isinstance(total, Performance):
        st.caption(
            f"Gain et performance du {day(total.start)} au {day(total.end)}, hors versements."
            f" {PAST}"
        )
    else:
        unavailable("Performance", total)
    st.caption(
        f"Sources : {board.source} ; cours de clôture, dont la source et la date figurent ligne par"
        " ligne dans la vue Portefeuille."
    )

    st.subheader("Répartition")
    if valuation.allocation:
        shares = sorted(valuation.allocation.items(), key=lambda item: item[1], reverse=True)
        charts.bars(
            [(CLASSES[name], float(share), percent(share)) for name, share in shares],
            "Part de chaque classe d'actifs dans la valeur connue",
        )
        st.caption("Part de la valeur connue.")
    else:
        st.info("Répartition impossible : la valeur connue est nulle ou négative.")

    st.subheader("Historique")
    history = board.reporting.history(board.portfolio.name)
    if isinstance(history, Unavailable):
        unavailable("Historique", history)
        return
    charts.lines(
        {
            "Valeur": [(d.day, _height(d.value), euros(d.value)) for d in history],
            "Versements nets": [
                (d.day, _height(d.contributed), euros(d.contributed)) for d in history
            ],
        },
        "Valeur du portefeuille et versements nets, jour par jour",
        unit="€",
    )
    gaps = sum(item.value is None for item in history)
    if gaps:
        st.warning(f"{gaps} jours sans valeur : un cours manque, la courbe s'interrompt.")
    st.caption("L'écart entre les deux courbes est votre gain ou votre perte.")
    with st.expander("Voir les valeurs"):
        table(
            [
                {
                    "Date": day(item.day),
                    "Valeur": amount(item.value),
                    "Versements nets": amount(item.contributed),
                }
                for item in reversed(history)
            ],
            {"Valeur": euro_cell, "Versements nets": euro_cell},
        )


def _height(money: Money | None) -> float | None:
    return None if money is None else float(money.amount)


def holdings(board: Board) -> None:
    by_class: dict[str, list[ValuedPosition]] = {"STOCK": [], "FUND": [], "CRYPTO": []}
    for item in board.valuation.positions:
        by_class.setdefault(item.position.instrument.asset_class.value, []).append(item)
    for asset_class, items in by_class.items():
        st.subheader(CLASSES[asset_class])
        if not items:
            st.caption("Aucune ligne.")
            continue
        items.sort(key=lambda item: amount(item.value) or Decimal(0), reverse=True)
        table(
            [_holding(item) for item in items],
            {
                "Quantité": number,
                "Prix d'acquisition": euro_cell,
                "Coût total": euro_cell,
                "Dernier cours": euro_cell,
                "Valeur": euro_cell,
                "Plus ou moins-value": gain_cell,
                "En %": change_cell,
                "Part": percent,
            },
        )
    st.subheader("Liquidités")
    table(
        [{"Compte": c.account, "Solde": euros(c.balance)} for c in board.status.cash]
        or [{"Compte": "", "Solde": euros(board.valuation.cash)}]
    )
    st.caption(
        f"Quantités, coûts et soldes : {board.source}. Le prix d'acquisition est un coût moyen,"
        " frais d'achat compris ; ce n'est pas un calcul fiscal. Les plus-values sont latentes et"
        " avant impôt."
    )


def _holding(item: ValuedPosition) -> Row:
    position = item.position
    cost = position.cost
    change = None
    if item.gain is not None and cost is not None and cost.amount > 0:
        change = item.gain.amount / cost.amount
    return {
        "Nom": position.instrument.name,
        "Valeur": amount(item.value),
        "Plus ou moins-value": amount(item.gain),
        "En %": change,
        "Part": item.weight,
        "Quantité": position.quantity.value,
        "Prix d'acquisition": None if cost is None else cost.amount / position.quantity.value,
        "Coût total": amount(cost),
        "Dernier cours": item.price,
        "Date du cours": day(item.price_day),
        "État": DATA_STATES[item.state.value],
        "Source": item.source or "aucune",
        "Code": position.instrument.symbol,
        "Compte": position.account,
    }
