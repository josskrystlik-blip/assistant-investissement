"""`trading-approval-mcp` : proposer, consulter, refuser. Rien ici ne peut approuver.

Le compte `ta_propose` n'a aucun droit d'écriture sur les approbations : même une erreur dans ce
fichier ne pourrait pas en créer une.
"""

from decimal import Decimal
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field
from sqlalchemy import Connection, Engine

from trading_assistant.approval.adapters.postgres import PostgresApprovalStore
from trading_assistant.decision.adapters.postgres import PostgresProposalStore
from trading_assistant.decision.application.service import DecisionService
from trading_assistant.decision.domain.proposal import Justification, ProposalRecord
from trading_assistant.decision.ports import WeightRequest
from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.mcp.server import (
    NOTICE,
    Answer,
    Database,
    StrictServer,
    percent,
    serve,
)
from trading_assistant.risk.domain.operation import Mode, Side
from trading_assistant.risk.domain.rules import RuleResult
from trading_assistant.shared.clock import Clock, iso_utc
from trading_assistant.shared.config import Settings
from trading_assistant.shared.money import plain

ACTOR = "agent-mcp"
HUMAN_ACTION = "ACTION_HUMAINE_REQUISE"
_MESSAGE = (
    "Seul l'utilisateur peut approuver, avec sa clé d'accès, dans la console. Donnez-lui ce lien."
)
# Les autres règles mesurent un montant, une quantité ou un état sans intérêt pour un agent.
_RATIO_RULES = frozenset({"R-02", "R-03", "R-04", "R-06", "R-07", "R-11"})
_READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
_CLOSE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)

Identifier = Annotated[str, Field(description="Identifiant de la proposition", max_length=36)]
Number = Annotated[str, Field(pattern=r"^[0-9]{1,18}(\.[0-9]{1,18})?$")]
Text = Annotated[str, Field(min_length=1, max_length=2000)]


class Rule(Answer):
    rule: str
    outcome: str
    detail: str
    measured_percent: str | None
    limit_percent: str | None


class Step(Answer):
    state: str
    occurred_at: str
    actor: str
    reason: str


class Order(Answer):
    id: str
    state: str
    mode: str
    side: str
    symbol: str
    account: str
    limit_price_eur: str
    valid_until: str
    console_url: str


class Proposed(Order):
    accepted: bool
    rules: list[Rule]
    message: str


class PendingOrders(Answer):
    orders: list[Order]
    is_halted: bool


class Check(Answer):
    evaluated_at: str
    risk_profile_version: int
    accepted: bool
    rules: list[Rule]


class OrderDetails(Order):
    created_by: str
    created_at: str
    summary: str
    risks: list[str]
    assumptions: list[str]
    checks: list[Check]
    history: list[Step]


class HumanAction(Answer):
    status: str
    id: str
    state: str
    console_url: str
    message: str


class HistoryLine(Order):
    signed_at: str | None
    risk_profile_version: int | None
    history: list[Step]


class ApprovalHistory(Answer):
    proposals: list[HistoryLine]


def _rule(result: RuleResult) -> Rule:
    def ratio(value: str | None) -> str | None:
        shown = value is not None and result.rule in _RATIO_RULES
        return percent(Decimal(value)) if shown and value is not None else None

    return Rule(
        rule=result.rule,
        outcome=result.outcome.value,
        detail=result.detail,
        measured_percent=ratio(result.measured),
        limit_percent=ratio(result.limit),
    )


def _steps(record: ProposalRecord) -> list[Step]:
    return [
        Step(
            state=event.state.value,
            occurred_at=iso_utc(event.occurred_at),
            actor=event.actor,
            reason=event.reason,
        )
        for event in record.events
    ]


def build(engine: Engine, clock: Clock, settings: Settings) -> MCPServer:
    server = StrictServer(
        "trading-approval-mcp",
        instructions=(
            "Propose des ordres à l'utilisateur. Aucun outil n'approuve ni n'envoie d'ordre. "
            + NOTICE
        ),
        log_level=None,
    )
    database = Database(engine, "ta_propose", read_only=False)
    origin = wiring.console_origin(settings.console_port)

    def decisions(connection: Connection) -> DecisionService:
        return wiring.decisions(connection, clock, ACTOR)

    def order(record: ProposalRecord) -> Order:
        """Sans quantité ni montant."""
        found = record.proposal.operation
        return Order(
            id=record.proposal.id,
            state=record.state.value,
            mode=found.mode.value,
            side=found.side.value,
            symbol=found.symbol,
            account=found.account,
            limit_price_eur=plain(found.limit_price),
            valid_until=iso_utc(found.valid_until),
            console_url=f"{origin}/proposals/{record.proposal.id}",
        )

    @server.tool(annotations=_WRITE)
    def propose_order(  # noqa: PLR0913, PLR0917
        portfolio: Annotated[str, Field(description="Nom du portefeuille", max_length=100)],
        mode: Annotated[Mode, Field(description="PAPER : simulation. REAL : ordre réel.")],
        side: Side,
        symbol: Annotated[str, Field(description="ISIN, ou sigle crypto", max_length=15)],
        target_weight_percent: Annotated[
            Number,
            Field(
                description="Part visée de l'actif après l'ordre, en % du total. 0 : tout vendre"
            ),
        ],
        limit_price_eur: Annotated[Number, Field(description="Prix limite en euros")],
        valid_minutes: Annotated[int, Field(gt=0, le=525_600)],
        summary: Annotated[Text, Field(description="Pourquoi cet ordre")],
        risks: Annotated[list[Text], Field(min_length=1, max_length=20)],
        assumptions: Annotated[list[Text], Field(max_length=20)] = [],  # noqa: B006
        account: Annotated[str, Field(description="DEFAULT, PEA...", max_length=64)] = "DEFAULT",
        supersedes_id: Annotated[
            str | None, Field(description="Proposition ouverte à remplacer", max_length=36)
        ] = None,
    ) -> Proposed:
        """Soumet un ordre aux règles de risque. Accepté, il attend l'utilisateur.

        Le code calcule la quantité et le montant à partir de la part visée.
        """
        with database.session() as connection:
            decision = decisions(connection).propose_weight(
                WeightRequest(
                    portfolio=portfolio,
                    account=account,
                    mode=mode,
                    side=side,
                    symbol=symbol,
                    target_weight=Decimal(target_weight_percent) / 100,
                    limit_price=limit_price_eur,
                    valid_minutes=valid_minutes,
                    justification=Justification(summary, tuple(risks), tuple(assumptions)),
                    supersedes_id=supersedes_id,
                )
            )
            accepted = decision.verdict.accepted
            return Proposed(
                **order(decision.record).model_dump(),
                accepted=accepted,
                rules=[_rule(item) for item in decision.verdict.results],
                message=_MESSAGE if accepted else "Refusé par les règles de risque.",
            )

    @server.tool(annotations=_READ)
    def get_pending_orders() -> PendingOrders:
        """Propositions encore valables, en attente ou approuvées."""
        with database.session() as connection:
            store = PostgresProposalStore(connection)
            return PendingOrders(
                orders=[
                    order(record)
                    for record in store.open()
                    if record.proposal.operation.valid_until > clock.now()
                ],
                is_halted=store.is_halted(),
            )

    @server.tool(annotations=_READ)
    def get_order_details(id: Identifier) -> OrderDetails:  # noqa: A002
        """Une proposition, ses contrôles et son historique. Quantité et montants sont masqués."""
        with database.session() as connection:
            store = PostgresProposalStore(connection)
            record = store.get(id)
            why = record.proposal.justification
            return OrderDetails(
                **order(record).model_dump(),
                created_by=record.proposal.created_by,
                created_at=iso_utc(record.proposal.created_at),
                summary=why.summary,
                risks=list(why.risks),
                assumptions=list(why.assumptions),
                checks=[
                    Check(
                        evaluated_at=iso_utc(verdict.evaluated_at),
                        risk_profile_version=verdict.profile_version,
                        accepted=verdict.accepted,
                        rules=[_rule(item) for item in verdict.results],
                    )
                    for verdict in store.verdicts(id)
                ],
                history=_steps(record),
            )

    @server.tool(annotations=_WRITE)
    def approve_order(id: Identifier) -> HumanAction:  # noqa: A002
        """N'approuve pas : rend le lien où l'utilisateur, et lui seul, peut le faire."""
        with database.session() as connection:
            record = decisions(connection).get(id)
            wiring.audit_log(connection, clock).record(
                ACTOR, "APPROVAL_LINK_REQUESTED", {"proposal": record.proposal.id}
            )
            found = order(record)
            return HumanAction(
                status=HUMAN_ACTION,
                id=found.id,
                state=found.state,
                console_url=found.console_url,
                message=_MESSAGE,
            )

    @server.tool(annotations=_CLOSE)
    def reject_order(id: Identifier, reason: Text) -> Order:  # noqa: A002
        """Refuse une proposition encore en attente. C'est définitif."""
        with database.session() as connection:
            return order(decisions(connection).reject(id, reason))

    @server.tool(annotations=_READ)
    def get_approval_history(
        limit: Annotated[int, Field(ge=1, le=100, description="Nombre de propositions")] = 20,
    ) -> ApprovalHistory:
        """Dernières propositions et ce que l'utilisateur en a fait."""
        with database.session() as connection:
            signed = {a.proposal_id: a for a in PostgresApprovalStore(connection).approvals()}
            lines = []
            for record in PostgresProposalStore(connection).recent(limit):
                approval = signed.get(record.proposal.id)
                lines.append(
                    HistoryLine(
                        **order(record).model_dump(),
                        signed_at=iso_utc(approval.approved_at) if approval else None,
                        risk_profile_version=approval.profile_version if approval else None,
                        history=_steps(record),
                    )
                )
            return ApprovalHistory(proposals=lines)

    return server


def main() -> None:
    serve(build)
