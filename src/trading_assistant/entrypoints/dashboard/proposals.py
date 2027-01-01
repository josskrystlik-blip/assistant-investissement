"""Vue propositions : ordres en attente et historique des décisions."""

import streamlit as st

from trading_assistant.decision.adapters.postgres import PostgresProposalStore
from trading_assistant.decision.domain.proposal import ProposalRecord
from trading_assistant.decision.domain.state import State
from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.dashboard.board import Board, Row, table
from trading_assistant.entrypoints.dashboard.wording import (
    MODES,
    OUTCOMES,
    SIDES,
    STANCES,
    STATES,
    euros,
    moment,
    number,
)

_RECENT = 50


def proposals(board: Board) -> None:
    store = PostgresProposalStore(board.connection)
    now = board.clock.now()
    mine = [r for r in store.open() if r.proposal.portfolio_id == board.portfolio.id]
    alive = [r for r in mine if r.proposal.operation.valid_until > now]
    waiting = [r for r in alive if r.state is State.PENDING_APPROVAL]
    approved = [r for r in alive if r.state is State.APPROVED]
    st.subheader("En attente de votre décision")
    for record in waiting:
        _proposal(board, store, record)
    if not waiting:
        st.caption("Aucune proposition en attente.")
    if approved:
        st.subheader("Approuvées, pas encore exécutées")
        for record in approved:
            _proposal(board, store, record)
    st.subheader("Historique")
    recent = [r for r in store.recent(_RECENT) if r.proposal.portfolio_id == board.portfolio.id]
    past = [r for r in reversed(recent) if r not in alive]
    if not past:
        st.caption("Aucune proposition passée.")
        return
    table([_decision(board, record) for record in past])
    st.caption(
        f"Parmi les {_RECENT} dernières propositions. Source : base locale, empreinte vérifiée à"
        " chaque lecture."
    )
    chosen = st.selectbox(
        "Voir le détail d'une proposition",
        past,
        index=None,
        placeholder="Choisir",
        format_func=lambda r: f"{moment(r.proposal.created_at)} · {_order(r)}",
        key="past",
    )
    if chosen is not None:
        _proposal(board, store, chosen)


def _order(record: ProposalRecord) -> str:
    order = record.proposal.operation
    return f"{SIDES[order.side.value]} {number(order.quantity.value)} {order.symbol}"


def _decision(board: Board, record: ProposalRecord) -> Row:
    order, last = record.proposal.operation, record.events[-1]
    is_late = record.state in {State.PENDING_APPROVAL, State.APPROVED}
    return {
        "Créée": moment(record.proposal.created_at),
        "Ordre": _order(record),
        "Nom": board.name(order.symbol),
        "Mode": MODES[order.mode.value],
        "Montant maximum": euros(order.max_amount),
        "Résultat": "Expirée" if is_late else STATES[record.state.value],
        "Le": moment(order.valid_until if is_late else last.occurred_at),
        "Par": last.actor,
        "Raison": last.reason,
    }


def _proposal(board: Board, store: PostgresProposalStore, record: ProposalRecord) -> None:
    proposal = record.proposal
    order, why = proposal.operation, proposal.justification
    with st.container(border=True):
        st.markdown(f"**{_order(record)}** · {MODES[order.mode.value]}")
        st.text(board.name(order.symbol))
        table(
            [
                {
                    "Prix limite": f"{number(order.limit_price)}\u00a0€",
                    "Montant maximum": euros(order.max_amount),
                    "Frais estimés": euros(order.estimated_costs),
                    "Compte": order.account,
                    "Valable jusqu'à": moment(order.valid_until),
                    "Demandée par": proposal.created_by,
                }
            ]
        )
        st.markdown("**Justification**")
        st.text(why.summary)
        st.markdown("**Risques**")
        for risk in why.risks:
            st.text(f"• {risk}")
        for opinion in why.opinions:
            st.text(f"{opinion.agent}, {STANCES[opinion.stance.value].lower()} : {opinion.summary}")
        for verdict in store.verdicts(proposal.id)[-1:]:
            with st.expander(f"Règles de risque, vérifiées le {moment(verdict.evaluated_at)}"):
                table(
                    [
                        {
                            "Règle": result.rule,
                            "Contrôle": result.detail,
                            "Résultat": OUTCOMES[result.outcome.value],
                            "Mesuré": result.measured or "",
                            "Limite": result.limit or "",
                        }
                        for result in verdict.results
                    ]
                )
        with st.expander("Étapes"):
            table(
                [
                    {
                        "Le": moment(event.occurred_at),
                        "État": STATES[event.state.value],
                        "Par": event.actor,
                        "Raison": event.reason,
                    }
                    for event in record.events
                ]
            )
        if record.state is State.PENDING_APPROVAL and order.valid_until > board.clock.now():
            address = wiring.console_origin(board.options.console_port)
            st.link_button("Décider dans la console", f"{address}/proposals/{proposal.id}")
