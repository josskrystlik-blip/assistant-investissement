"""Clés d'accès, revérification et arrêt d'urgence. Aucune commande n'approuve ni ne reprend."""

import argparse

from sqlalchemy import Connection

from trading_assistant.approval.adapters.postgres import PostgresApprovalStore
from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.cli import market
from trading_assistant.shared.clock import SystemClock, iso_utc
from trading_assistant.shared.config import Settings

_CLOCK = SystemClock()
_ACTOR = "utilisateur-cli"


def _invite(connection: Connection, _arguments: argparse.Namespace) -> int:
    code = wiring.key_administration(connection, _CLOCK, _ACTOR).invite()
    market.write(
        f"Ouvrez {wiring.console_origin(Settings().console_port)}/enroll et saisissez ce code :",
        code,
        "Il sert une seule fois et expire dans 10 minutes. Ne le transmettez à personne.",
    )
    return 0


def _revoke(connection: Connection, arguments: argparse.Namespace) -> int:
    wiring.key_administration(connection, _CLOCK, _ACTOR).revoke(arguments.id, arguments.reason)
    market.write("Clé révoquée : elle ne peut plus rien signer.")
    return 0


def _list(connection: Connection, _arguments: argparse.Namespace) -> int:
    for key in PostgresApprovalStore(connection).all_keys():
        state = f"révoquée le {iso_utc(key.revoked_at)}" if key.revoked_at else "active"
        market.write(f"{key.id} | {key.label} | créée le {iso_utc(key.created_at)} | {state}")
    return 0


def _verify(connection: Connection, _arguments: argparse.Namespace) -> int:
    port = Settings().console_port
    count = wiring.approvals(connection, _CLOCK, _ACTOR, port).verify_all()
    market.write(f"{count} signatures vérifiées, toutes valables.")
    return 0


def _halt(connection: Connection, arguments: argparse.Namespace) -> int:
    port = Settings().console_port
    count = wiring.approvals(connection, _CLOCK, _ACTOR, port).halt(arguments.reason)
    market.write(
        f"Arrêt d'urgence actif. {count} propositions annulées.",
        "La reprise se fait dans la console, avec votre clé d'accès.",
    )
    return 0


def add_commands(commands: market.Commands) -> None:
    invite = commands.add_parser("passkey-invite", help="inviter une nouvelle clé d'accès")
    invite.set_defaults(run=_invite)
    revoke = commands.add_parser("passkey-revoke", help="révoquer une clé d'accès")
    revoke.add_argument("id")
    revoke.set_defaults(run=_revoke)
    commands.add_parser("passkeys", help="lister les clés d'accès").set_defaults(run=_list)
    verify = commands.add_parser("signatures-verify", help="revérifier toutes les signatures")
    verify.set_defaults(run=_verify)
    halt = commands.add_parser("halt", help="arrêt d'urgence : tout bloquer immédiatement")
    halt.set_defaults(run=_halt)
    for command in (revoke, halt):
        command.add_argument("--reason", required=True)
