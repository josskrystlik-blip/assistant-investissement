"""Commandes de profil de risque et de propositions. Aucune n'approuve ni ne passe un ordre."""

import argparse

from sqlalchemy import Connection

from trading_assistant.audit.adapters.postgres import PostgresAuditStore
from trading_assistant.audit.application.service import AuditLog
from trading_assistant.decision.adapters.facts import PortfolioFacts
from trading_assistant.decision.adapters.postgres import PostgresProposalStore
from trading_assistant.decision.adapters.request_json import read_request
from trading_assistant.decision.application.service import DecisionService
from trading_assistant.decision.domain.proposal import ProposalRecord
from trading_assistant.entrypoints.cli import market
from trading_assistant.market_data.adapters.postgres import PostgresMarketDataStore
from trading_assistant.portfolio.adapters.postgres import PostgresPortfolioStore
from trading_assistant.portfolio.application.service import PortfolioService
from trading_assistant.portfolio.domain.instrument import AssetClass, Instrument
from trading_assistant.risk.adapters.postgres import PostgresRiskProfileStore
from trading_assistant.risk.adapters.profile_json import read_limits
from trading_assistant.risk.application.service import RiskProfileService
from trading_assistant.risk.domain.profile import ASSET_CLASSES, RiskProfile
from trading_assistant.risk.domain.rules import RuleResult
from trading_assistant.shared.canonical import canonical_json
from trading_assistant.shared.clock import SystemClock, iso_utc

_CLOCK = SystemClock()
_ACTOR = "utilisateur-cli"
_RECENT = 20


def _audit(connection: Connection) -> AuditLog:
    return AuditLog(PostgresAuditStore(connection), _CLOCK)


def _profiles(connection: Connection) -> RiskProfileService:
    return RiskProfileService(
        PostgresRiskProfileStore(connection), _audit(connection), _CLOCK, _ACTOR
    )


def _service(connection: Connection) -> DecisionService:
    facts = PortfolioFacts(PostgresPortfolioStore(connection), PostgresMarketDataStore(connection))
    return DecisionService(
        PostgresProposalStore(connection),
        PostgresRiskProfileStore(connection),
        facts,
        _audit(connection),
        _CLOCK,
        _ACTOR,
    )


def _show_profile(profile: RiskProfile) -> None:
    market.write(
        f"Profil de risque version {profile.version} : {profile.status}",
        canonical_json(profile.limits.as_json()),
        "Non réglés : " + (", ".join(profile.limits.missing) or "aucun"),
    )


def _profile_set(connection: Connection, arguments: argparse.Namespace) -> int:
    limits = read_limits(market.read_input(arguments.file))
    _show_profile(_profiles(connection).record(limits, confirmed=arguments.confirm))
    return 0


def _profile_show(connection: Connection, _arguments: argparse.Namespace) -> int:
    _show_profile(_profiles(connection).current())
    return 0


def _instrument_add(connection: Connection, arguments: argparse.Namespace) -> int:
    instrument = Instrument(AssetClass(arguments.asset_class), arguments.symbol, arguments.name)
    portfolios = PostgresPortfolioStore(connection)
    PortfolioService(portfolios, _audit(connection), _CLOCK, _ACTOR).add_instrument(instrument)
    market.write(f"{instrument.symbol} est connu. Étape suivante : listing-search.")
    return 0


def _describe(record: ProposalRecord) -> str:
    order = record.proposal.operation
    return (
        f"{record.proposal.id} | {record.state} | {order.mode} | {order.account} | {order.side}"
        f" {order.quantity} {order.symbol} | limite {order.limit_price.normalize():f} EUR"
        f" | maximum {order.max_amount} | valable jusqu'au {iso_utc(order.valid_until)}"
    )


def _rule(result: RuleResult) -> str:
    values = f" ({result.measured or '-'} / {result.limit or '-'})"
    return f"  {result.rule} {result.outcome} : {result.detail}{values}"


def _propose(connection: Connection, arguments: argparse.Namespace) -> int:
    decision = _service(connection).propose(read_request(market.read_input(arguments.file)))
    market.write(_describe(decision.record), *(_rule(item) for item in decision.verdict.results))
    if not decision.verdict.accepted:
        market.write("REFUSÉE par les règles de risque.")
        return 3
    market.write("En attente de votre approbation. Aucun ordre n'est passé.")
    return 0


def _list(connection: Connection, _arguments: argparse.Namespace) -> int:
    market.write(*(_describe(r) for r in PostgresProposalStore(connection).recent(_RECENT)))
    return 0


def _show(connection: Connection, arguments: argparse.Namespace) -> int:
    store = PostgresProposalStore(connection)
    record = store.get(arguments.id)
    why = record.proposal.justification
    market.write(
        _describe(record),
        f"Empreinte : {record.proposal.digest}",
        f"Frais estimés : {record.proposal.operation.estimated_costs}",
        f"Justification : {why.summary}",
        *(f"Risque : {risk}" for risk in why.risks),
        *(f"Hypothèse : {assumption}" for assumption in why.assumptions),
        *(f"Avis de {o.agent} : {o.stance}, {o.summary}" for o in why.opinions),
    )
    for verdict in store.verdicts(arguments.id):
        market.write(
            f"Contrôle du {iso_utc(verdict.evaluated_at)}, profil {verdict.profile_version} : "
            + ("accepté" if verdict.accepted else "refusé"),
            *(_rule(item) for item in verdict.results),
        )
    market.write(*(f"{iso_utc(e.occurred_at)} | {e.state} | {e.reason}" for e in record.events))
    return 0


def _reject(connection: Connection, arguments: argparse.Namespace) -> int:
    market.write(_describe(_service(connection).reject(arguments.id, arguments.reason)))
    return 0


def _cancel(connection: Connection, arguments: argparse.Namespace) -> int:
    market.write(_describe(_service(connection).cancel(arguments.id, arguments.reason)))
    return 0


def _expire(connection: Connection, _arguments: argparse.Namespace) -> int:
    market.write(f"{len(_service(connection).expire())} propositions expirées.")
    return 0


def add_commands(commands: market.Commands) -> None:
    file_help = "chemin du fichier JSON, ou - pour l'entrée standard"
    profile_set = commands.add_parser("risk-set", help="enregistrer ses limites de risque")
    profile_set.add_argument("file", help=file_help)
    profile_set.add_argument(
        "--confirm", action="store_true", help="ces limites sont les miennes, et non un essai"
    )
    profile_set.set_defaults(run=_profile_set)
    profile_show = commands.add_parser("risk-show", help="afficher ses limites de risque")
    profile_show.set_defaults(run=_profile_show)

    add = commands.add_parser("instrument-add", help="faire connaître un instrument non détenu")
    add.add_argument("asset_class", choices=ASSET_CLASSES)
    add.add_argument("symbol", help="ISIN ou sigle")
    add.add_argument("name")
    add.set_defaults(run=_instrument_add)

    propose = commands.add_parser("propose", help="soumettre une proposition aux règles de risque")
    propose.add_argument("file", help=file_help)
    propose.set_defaults(run=_propose)
    commands.add_parser("proposals", help="dernières propositions").set_defaults(run=_list)
    expire = commands.add_parser("proposals-expire", help="clore les propositions périmées")
    expire.set_defaults(run=_expire)
    show = commands.add_parser("proposal-show", help="détail d'une proposition")
    show.set_defaults(run=_show)
    reject = commands.add_parser("proposal-reject", help="refuser une proposition")
    reject.set_defaults(run=_reject)
    cancel = commands.add_parser("proposal-cancel", help="annuler une proposition")
    cancel.set_defaults(run=_cancel)
    for command in (show, reject, cancel):
        command.add_argument("id")
    for command in (reject, cancel):
        command.add_argument("--reason", required=True)
