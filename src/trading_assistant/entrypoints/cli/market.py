"""Commandes de prix, de valorisation et de performance."""

import argparse
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import Connection

from trading_assistant.audit.adapters.postgres import PostgresAuditStore
from trading_assistant.audit.application.service import AuditLog
from trading_assistant.market_data.adapters.eodhd import EodhdProvider, new_client
from trading_assistant.market_data.adapters.postgres import PostgresMarketDataStore
from trading_assistant.market_data.adapters.price_csv import read_prices
from trading_assistant.market_data.application.service import MarketDataService
from trading_assistant.market_data.domain.indicators import compute
from trading_assistant.market_data.ports import MANUAL
from trading_assistant.portfolio.adapters.market_prices import MarketPrices
from trading_assistant.portfolio.adapters.postgres import PostgresPortfolioStore
from trading_assistant.portfolio.application.reporting import PortfolioReporting
from trading_assistant.portfolio.domain.performance import Unavailable
from trading_assistant.shared.clock import SystemClock
from trading_assistant.shared.config import Settings
from trading_assistant.shared.errors import MarketDataError

_CLOCK = SystemClock()
_PAST = "Résultats passés : ils ne garantissent rien pour l'avenir."

type _Commands = argparse._SubParsersAction[argparse.ArgumentParser]


def _write(*lines: str) -> None:
    sys.stdout.write("".join(f"{line}\n" for line in lines))


def read_input(name: str) -> bytes:
    return sys.stdin.buffer.read() if name == "-" else Path(name).read_bytes()


def _service(connection: Connection) -> MarketDataService:
    audit = AuditLog(PostgresAuditStore(connection), _CLOCK)
    return MarketDataService(PostgresMarketDataStore(connection), audit, _CLOCK, "utilisateur-cli")


def _reporting(connection: Connection) -> PortfolioReporting:
    prices = MarketPrices(PostgresMarketDataStore(connection))
    return PortfolioReporting(PostgresPortfolioStore(connection), prices, _CLOCK)


def _provider() -> EodhdProvider:
    key = Settings().eodhd_key()
    if key is None:
        raise MarketDataError("clé EODHD absente")
    return EodhdProvider(new_client(), key)


def _search(connection: Connection, arguments: argparse.Namespace) -> int:
    found = _service(connection).search(arguments.symbol, _provider())
    if not found:
        _write("Aucune cotation trouvée. Voir le suivi manuel dans docs/PRICES_GUIDE.md.")
        return 0
    _write(*(f"{c.provider_symbol} | {c.currency} | {c.name}" for c in found))
    return 0


def _confirm(connection: Connection, arguments: argparse.Namespace) -> int:
    provider = MANUAL if arguments.manual else EodhdProvider.name
    listing = _service(connection).confirm(
        arguments.symbol, provider, arguments.provider_symbol or ""
    )
    _write(f"{listing.symbol} est suivi par {listing.provider}:{listing.provider_symbol}.")
    return 0


def _update(connection: Connection, _arguments: argparse.Namespace) -> int:
    results = _service(connection).update(_provider())
    if not results:
        _write("Aucune cotation confirmée.")
    for result in results:
        details = [f"{result.new_bars} séances ajoutées", f"dernière : {result.last_day}"]
        if result.is_limited:
            details.append("historique raccourci par l'abonnement")
        if result.error:
            details.append(f"ÉCHEC : {result.error}")
        _write(f"{result.symbol} | " + " | ".join(details))
    return 1 if any(result.error for result in results) else 0


def _enter(connection: Connection, arguments: argparse.Namespace) -> int:
    count = _service(connection).import_manual(read_prices(read_input(arguments.file)))
    _write(f"{count} cours ajoutés ou corrigés.")
    return 0


def _value(connection: Connection, arguments: argparse.Namespace) -> int:
    valuation = _reporting(connection).valuation(arguments.portfolio)
    for item in valuation.positions:
        _write(
            f"{item.position.account} | {item.position.instrument.symbol}"
            f" | {item.position.instrument.name} | {item.position.quantity}"
            f" | cours {_or_unknown(item.price)} du {_or_unknown(item.price_day)}"
            f" ({item.source or 'sans source'}, {item.state})"
            f" | valeur {_or_unknown(item.value)} | plus-value latente {_or_unknown(item.gain)}"
            f" | {_percent(item.weight)}"
        )
    _write(f"Espèces : {valuation.cash}")
    _write(f"Total : {valuation.total}")
    if not valuation.is_complete:
        _write(f"TOTAL INCOMPLET, sans prix pour : {', '.join(valuation.unpriced)}")
    parts = (f"{name} {_percent(weight)}" for name, weight in valuation.allocation.items())
    _write("Répartition : " + ", ".join(parts))
    _write("Ces cours de clôture peuvent différer de ceux de Trade Republic.")
    return 0


def _performance(connection: Connection, arguments: argparse.Namespace) -> int:
    results = _reporting(connection).performance(
        arguments.portfolio, arguments.start, arguments.end
    )
    for result in results:
        if isinstance(result, Unavailable):
            _write(f"{result.scope} : non calculable ({' ; '.join(result.reasons)})")
            continue
        _write(
            f"{result.scope} du {result.start} au {result.end}",
            f"  valeur {result.start_value} puis {result.end_value}",
            f"  apports nets {result.net_flows}, gain {result.gain}",
            f"  pondérée par le temps {_percent(result.time_weighted)}"
            f" (par an : {_percent(result.annualised)})",
            f"  pondérée par les flux, par an : {_percent(result.money_weighted)}",
            f"  plus forte baisse {_percent(result.max_drawdown)}",
        )
    _write(_PAST)
    return 0


def _indicators(connection: Connection, arguments: argparse.Namespace) -> int:
    series = PostgresMarketDataStore(connection).series([arguments.symbol])
    if arguments.symbol not in series:
        raise MarketDataError("cotation non confirmée")
    found = series[arguments.symbol]
    result = compute(found)
    state = found.state(_CLOCK.now().date())
    _write(
        f"{arguments.symbol} | {found.listing.provider}:{found.listing.provider_symbol}"
        f" | {result.bar_count} séances | dernière : {_or_unknown(found.last_day)} | {state}",
        f"Clôture {_number(result.close)}",
        f"Moyennes 20 / 50 / 200 : {_number(result.sma_20)} / {_number(result.sma_50)}"
        f" / {_number(result.sma_200)}",
        f"RSI 14 : {_number(result.rsi_14)}",
        f"MACD : {_number(result.macd.line if result.macd else None)}, signal"
        f" {_number(result.macd.signal if result.macd else None)}",
        f"Volatilité annuelle : {_percent(result.annual_volatility)}",
        f"Plus bas / plus haut sur 60 séances : {_number(result.support)}"
        f" / {_number(result.resistance)}",
        f"Volume moyen sur 20 séances : {_number(result.average_volume)}",
        _PAST,
    )
    return 0


def _or_unknown(value: object) -> str:
    return "inconnu" if value is None else str(value)


def _number(value: float | None) -> str:
    return "historique insuffisant" if value is None else f"{value:.4f}"


def _percent(value: object) -> str:
    return "non calculé" if value is None else f"{float(str(value)) * 100:.2f} %"


def add_commands(commands: _Commands) -> None:
    search = commands.add_parser("listing-search", help="chercher les cotations d'un instrument")
    search.add_argument("symbol", help="ISIN ou sigle")
    search.set_defaults(run=_search)

    confirm = commands.add_parser("listing-confirm", help="choisir la cotation à suivre")
    confirm.add_argument("symbol", help="ISIN ou sigle")
    choice = confirm.add_mutually_exclusive_group(required=True)
    choice.add_argument("provider_symbol", nargs="?", help="symbole rendu par listing-search")
    choice.add_argument("--manual", action="store_true", help="cours saisis à la main")
    confirm.set_defaults(run=_confirm)

    update = commands.add_parser("prices-update", help="compléter les cours de clôture")
    update.set_defaults(run=_update)

    enter = commands.add_parser("prices-import", help="importer des cours saisis à la main")
    enter.add_argument("file", help="chemin du fichier, ou - pour l'entrée standard")
    enter.set_defaults(run=_enter)

    value = commands.add_parser("value", help="valoriser le portefeuille")
    value.set_defaults(run=_value)

    performance = commands.add_parser("performance", help="mesurer la performance passée")
    performance.add_argument("--start", type=date.fromisoformat, help="AAAA-MM-JJ")
    performance.add_argument("--end", type=date.fromisoformat, help="AAAA-MM-JJ")
    performance.set_defaults(run=_performance)

    indicators = commands.add_parser("indicators", help="indicateurs techniques d'un instrument")
    indicators.add_argument("symbol", help="ISIN ou sigle")
    indicators.set_defaults(run=_indicators)

    for command in (value, performance):
        command.add_argument("--portfolio", required=True, help="nom du portefeuille")
