"""Assemble les services pour les commandes et la console, dans la transaction de l'appelant."""

from sqlalchemy import Connection

from trading_assistant.approval.adapters.postgres import PostgresApprovalStore
from trading_assistant.approval.adapters.webauthn import WebAuthnAuthenticator
from trading_assistant.approval.application.service import ApprovalService, KeyAdministration
from trading_assistant.audit.adapters.postgres import PostgresAuditStore
from trading_assistant.audit.application.service import AuditLog
from trading_assistant.decision.adapters.facts import PortfolioFacts
from trading_assistant.decision.adapters.postgres import PostgresProposalStore
from trading_assistant.decision.application.service import DecisionService
from trading_assistant.market_data.adapters.postgres import PostgresMarketDataStore
from trading_assistant.portfolio.adapters.postgres import PostgresPortfolioStore
from trading_assistant.risk.adapters.postgres import PostgresRiskProfileStore
from trading_assistant.risk.application.service import RiskProfileService
from trading_assistant.shared.clock import Clock

# Une clé d'accès est liée à ce nom : la console ne s'ouvre qu'avec lui, jamais avec 127.0.0.1.
RP_ID = "localhost"


def console_origin(port: int) -> str:
    return f"http://{RP_ID}:{port}"


def audit_log(connection: Connection, clock: Clock) -> AuditLog:
    return AuditLog(PostgresAuditStore(connection), clock)


def risk_profiles(connection: Connection, clock: Clock, actor: str) -> RiskProfileService:
    store = PostgresRiskProfileStore(connection)
    return RiskProfileService(store, audit_log(connection, clock), clock, actor)


def decisions(connection: Connection, clock: Clock, actor: str) -> DecisionService:
    return DecisionService(
        PostgresProposalStore(connection),
        PostgresRiskProfileStore(connection),
        PortfolioFacts(PostgresPortfolioStore(connection), PostgresMarketDataStore(connection)),
        audit_log(connection, clock),
        clock,
        actor,
    )


def key_administration(connection: Connection, clock: Clock, actor: str) -> KeyAdministration:
    store = PostgresApprovalStore(connection)
    return KeyAdministration(store, audit_log(connection, clock), clock, actor)


def approvals(connection: Connection, clock: Clock, actor: str, port: int) -> ApprovalService:
    return ApprovalService(
        PostgresApprovalStore(connection),
        WebAuthnAuthenticator(console_origin(port), RP_ID),
        decisions(connection, clock, actor),
        risk_profiles(connection, clock, actor),
        audit_log(connection, clock),
        clock,
        actor,
    )
