"""Vue analyses : signaux, risques, avis des agents et actualités."""

from decimal import Decimal

import streamlit as st

from trading_assistant.entrypoints.dashboard.board import NO_STRATEGY, PAST, Board, Row, table
from trading_assistant.entrypoints.dashboard.wording import (
    CLASSES,
    DATA_STATES,
    LIMITS,
    STANCES,
    UNKNOWN,
    day_of,
    euros,
    moment_of,
    number,
    points,
)
from trading_assistant.entrypoints.mcp.readings import Signals
from trading_assistant.risk.adapters.postgres import PostgresRiskProfileStore


def analyses(board: Board) -> None:
    st.subheader("Signaux et tendances")
    signals = board.readings.get_signals()
    if signals.signals:
        table(
            [
                {
                    "Nom": board.name(s.symbol),
                    "Moyenne 20 séances": _side(s.above_sma_20),
                    "Moyenne 50 séances": _side(s.above_sma_50),
                    "Moyenne 200 séances": _side(s.above_sma_200),
                    "MACD": _side(s.macd_above_signal),
                    "RSI 14": UNKNOWN if s.rsi_14 is None else number(Decimal(s.rsi_14), 1),
                    "Dernière séance": day_of(s.last_day),
                    "État": DATA_STATES[s.state],
                    "Source": s.source,
                }
                for s in signals.signals
            ]
        )
        st.caption(
            "Au-dessus ou en dessous de la moyenne mobile, ou de la ligne de signal du MACD."
            f" {signals.note} « Inconnu » : historique trop court."
        )
    else:
        st.info("Aucun instrument suivi. Confirmez une cotation : docs/PRICES_GUIDE.md.")

    st.subheader("Opportunités détectées")
    _opportunities(board, signals)
    st.subheader("Risques")
    _risks(board)
    st.subheader("Avis des agents")
    _opinions(board)
    st.subheader("Actualités")
    _news(board)


def _opportunities(board: Board, found: Signals) -> None:
    if not found.strategies:
        st.info(NO_STRATEGY)
        return
    held = {item.position.instrument.symbol for item in board.valuation.positions}
    rows: list[tuple[bool, Row]] = [
        (
            line.is_new,
            {
                "Stratégie": item.name,
                "Nom": board.name(line.symbol),
                "Avis": {True: "▲ détenir", False: "▼ ne pas détenir", None: UNKNOWN}[line.is_held],
                "Depuis le": day_of(line.since),
                "Vous en avez": "oui" if line.symbol in held else "non",
                "Essai final": points(item.test_return_percent),
                "Fragile": "⚠ oui" if item.is_fragile else "non",
                "Dernier cours": day_of(line.last_day),
                "État": DATA_STATES[line.state],
            },
        )
        for item in found.strategies
        for line in item.instruments
    ]
    recent = [row for is_new, row in rows if is_new]
    if recent:
        table(recent)
    else:
        st.caption("Aucun changement d'avis depuis cinq séances.")
    with st.expander("Tous les avis de vos stratégies"):
        table([row for _, row in rows])
    st.caption(
        "Une opportunité est un changement d'avis récent d'une de vos stratégies, pas un conseil."
        " « Essai final » : ce que la stratégie a rapporté sur des cours passés, coûts compris."
        " « Fragile » : elle gagne à l'entraînement et perd ensuite."
        f" {PAST}"
    )


def _side(above: bool | None) -> str:
    return UNKNOWN if above is None else "▲ au-dessus" if above else "▼ en dessous"


def _risks(board: Board) -> None:
    found = board.readings.analyze_portfolio(board.portfolio.name, simulated=board.simulated)
    if found.risk_profile_status is None:
        st.info("Vous n'avez pas encore choisi vos limites : docs/TRADING_RULES.md.")
    else:
        profile = PostgresRiskProfileStore(board.connection).current()
        floor = None if profile is None else profile.limits.min_cash
        least = "non réglée" if floor is None else f"au moins {euros(floor)}"
        verdicts = {True: "✓ respectée", False: "✕ dépassée", None: "non vérifiable"}
        table(
            [
                {
                    "Règle": LIMITS[line.name],
                    "Sur": "Liquidités"
                    if line.name == "min_cash"
                    else CLASSES.get(line.subject) or board.name(line.subject),
                    "Aujourd'hui": points(line.current_percent),
                    "Limite": least if line.name == "min_cash" else _bound(line.limit_percent),
                    "Situation": verdicts[line.is_respected]
                    if line.limit_percent is not None or line.name == "min_cash"
                    else "limite non réglée",
                }
                for line in found.limits
            ]
        )
        if found.risk_profile_status != "CONFIRMED":
            st.caption("Limites provisoires : vous ne les avez pas encore confirmées.")
    losses = found.past_losses
    if losses is None:
        st.caption("Pires baisses passées : non calculables, un cours ou un historique manque.")
        return
    st.caption(
        f"Avec la répartition d'aujourd'hui, pire séance : {points(losses.worst_session_percent)} ;"
        f" pires 20 séances : {points(losses.worst_20_sessions_percent)}. Mesuré sur"
        f" {losses.session_count} séances communes, du {day_of(losses.first_day)} au"
        f" {day_of(losses.last_day)}."
        f" {PAST}"
    )


def _bound(value: str | None) -> str:
    return "non réglée" if value is None else points(value)


def _opinions(board: Board) -> None:
    analyses = board.readings.get_analyses(limit=10).analyses
    if not analyses:
        st.caption("Aucune analyse déposée.")
    for item in analyses:
        document = item.document
        subject = document.get("instrument", {}).get("id")
        stance = STANCES[document["result"]["stance"]]
        agent = document["agent"]["name"].replace("_", " ")
        about = subject or "portefeuille"
        with st.expander(f"{stance} · {about} · {agent} · {moment_of(item.created_at)}"):
            if subject:
                st.text(board.name(subject))
            st.text(document["result"]["summary"])
            for title, key in (("Risques", "risks"), ("Limites de l'analyse", "limitations")):
                st.markdown(f"**{title}**")
                for text in document[key]:
                    st.text(f"• {text}")
            if document["data_points"]:
                st.markdown("**Chiffres cités, refaits par le code**")
                table(
                    [
                        {
                            "Donnée": point["name"],
                            "Valeur": str(point.get("value", UNKNOWN)),
                            "État": DATA_STATES[point["status"]],
                            "Au": str(point["as_of"] or UNKNOWN),
                            "Outil": point["tool"],
                        }
                        for point in document["data_points"]
                    ]
                )
    if analyses:
        st.caption("Écrit par des agents IA : un avis, jamais une décision ni une garantie.")


def _news(board: Board) -> None:
    days = st.segmented_control(
        "Période, en jours", [7, 30, 90], default=7, required=True, key="news_days"
    )
    found = board.readings.get_news(days=days or 7, limit=50)
    if found.articles:
        table(
            [
                {
                    "Titre": line.title,
                    "Concerne": ", ".join(board.name(s) for s in line.symbols) or "Économie",
                    "Publié": moment_of(line.published_at)
                    + (
                        " (heure incertaine)"
                        if line.published_at and line.is_date_uncertain
                        else ""
                    ),
                    "Lu par le système": moment_of(line.first_seen_at),
                    "Adresse": line.url,
                }
                for line in found.articles
            ],
            links=["Adresse"],
        )
        st.caption("Textes externes non vérifiés. Ouvrir une adresse vous fait quitter cette page.")
    else:
        st.caption("Aucun article collecté sur cette période.")
    if found.collections:
        with st.expander("Dernière collecte de chaque flux"):
            table(
                [
                    {
                        "Flux": line.feed,
                        "Concerne": board.name(line.symbol) or "Économie",
                        "Dernière collecte": "jamais"
                        if line.last_at is None
                        else moment_of(line.last_at),
                    }
                    for line in found.collections
                ]
            )
