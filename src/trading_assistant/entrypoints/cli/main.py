"""Commande d'administration locale : `ta audit-verify [--anchor SEQUENCE:EMPREINTE]`."""

import argparse
import re
import sys
from collections.abc import Sequence

import structlog
from sqlalchemy import create_engine

from trading_assistant.audit.adapters.postgres import PostgresAuditStore
from trading_assistant.audit.application.service import AuditLog
from trading_assistant.audit.domain.chain import ChainHead
from trading_assistant.shared.clock import SystemClock
from trading_assistant.shared.config import Settings
from trading_assistant.shared.errors import AppError
from trading_assistant.shared.logging import configure_logging


def parse_anchor(text: str) -> ChainHead:
    match = re.fullmatch(r"([0-9]+):([0-9a-f]{64})", text, re.ASCII)
    if match is None:
        raise argparse.ArgumentTypeError("format attendu : SEQUENCE:EMPREINTE")
    return ChainHead(int(match[1]), match[2])


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ta")
    commands = parser.add_subparsers(dest="command", required=True)
    verify = commands.add_parser("audit-verify", help="vérifier le journal d'audit")
    verify.add_argument("--anchor", type=parse_anchor, help="repère conservé hors du serveur")
    arguments = parser.parse_args(argv)

    configure_logging()
    engine = create_engine(Settings().database_url())
    try:
        with engine.connect() as connection:
            log = AuditLog(PostgresAuditStore(connection), SystemClock())
            head = log.verify(arguments.anchor)
    except AppError as error:
        structlog.get_logger().error("audit_invalide", code=error.code, detail=str(error))
        return 1
    finally:
        engine.dispose()
    sys.stdout.write(f"{head.sequence}:{head.entry_hash}\n")
    return 0
