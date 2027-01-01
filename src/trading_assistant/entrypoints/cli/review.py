"""Contrôle guidé : points à qualifier, puis comparaison des soldes, question par question.

Les valeurs reconstruites ne sont jamais montrées avant la réponse : le contrôle ne vaut que si
l'utilisateur lit son application. Rien n'est enregistré avant la dernière réponse.
"""

import argparse
from collections.abc import Callable, Iterable

from sqlalchemy import Connection

from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.cli import market
from trading_assistant.portfolio.adapters.postgres import PostgresPortfolioStore
from trading_assistant.portfolio.application.service import PortfolioService, PortfolioView
from trading_assistant.portfolio.domain.control import Blocker, ControlBalance, Discrepancy
from trading_assistant.portfolio.domain.ledger import Issue, IssueCode
from trading_assistant.portfolio.domain.movement import ZERO_QUANTITY
from trading_assistant.shared.clock import SystemClock
from trading_assistant.shared.errors import InvalidValueError
from trading_assistant.shared.money import Money, Quantity

_CLOCK = SystemClock()
_ACTOR = "utilisateur-cli"

type Answer = tuple[str, Money | None, str]


def parse_number(text: str) -> str:
    """Accepte l'écriture française (1 234,56 €). Un texte ambigu (1.234,56) reste refusé."""
    compact = "".join(text.split()).removesuffix("€")
    return compact if "." in compact else compact.replace(",", ".")


def write_discrepancies(found: Iterable[Discrepancy]) -> None:
    market.write("Écarts (application / reconstruit) :")
    for item in found:
        market.write(f"  {item.subject} : {item.expected} / {item.rebuilt}")


def _ask_value[T](question: str, parse: Callable[[str], T]) -> T | None:
    """Repose la question jusqu'à une valeur lisible. Une réponse vide rend None."""
    while True:
        text = input(question).strip()
        if not text:
            return None
        try:
            return parse(parse_number(text))
        except InvalidValueError:
            market.write("  Nombre illisible. Exemple : 1234,56")


def _cost(text: str) -> Money:
    cost = Money.of(text, "EUR")
    if cost.amount < 0:
        raise InvalidValueError("coût négatif")
    return cost


def _quantity(text: str) -> Quantity:
    quantity = Quantity.of(text)
    if quantity.value < 0:
        raise InvalidValueError("quantité négative")
    return quantity


def _ask_issue(issue: Issue) -> Answer | None:
    movement = issue.movement
    name = movement.instrument.name if movement.instrument else "sans titre"
    market.write(f"\n{movement.occurred_at:%d/%m/%Y} | {movement.type} | {name}")
    if issue.code is IssueCode.COST_UNKNOWN:
        market.write(f"  {movement.quantity} titre(s) entré(s) sans achat (staking, cadeau...).")
        cost = _ask_value("  Coût total en euros, 0 compris (Entrée : plus tard) : ", _cost)
        if cost is None:
            return None
        answer: Answer = (movement.reference, cost, "contrôle guidé : coût saisi")
        question = f"  Coût total de {cost}, définitif. Confirmer ? (oui/non) : "
    else:
        market.write(
            f"  Type inconnu. Effet lu : quantité {movement.quantity}, "
            f"espèces {movement.cash_effect}."
        )
        answer = (movement.reference, None, "contrôle guidé : effet vérifié dans l'application")
        question = "  Est-ce bien ce qu'affiche l'application ? Définitif. (oui/non) : "
    return answer if input(question).strip().lower() == "oui" else None


def _ask_control(view: PortfolioView, account: str) -> tuple[Money, dict[str, Quantity]] | None:
    market.write(f"\nCompte {account} : recopiez ce qu'affiche l'application.")
    cash = _ask_value(
        "  Espèces disponibles en euros (Entrée : plus tard) : ", lambda text: Money.of(text, "EUR")
    )
    if cash is None:
        return None
    quantities = {}
    for position in view.snapshot.positions:
        if position.account != account or position.quantity == ZERO_QUANTITY:
            continue
        instrument = position.instrument
        quantity = _ask_value(
            f"  Quantité de {instrument.name} ({instrument.symbol}), 0 si absente"
            " (Entrée : plus tard) : ",
            _quantity,
        )
        if quantity is None:
            return None
        quantities[instrument.symbol] = quantity
    while symbol := input("  Autre position affichée ? ISIN ou sigle (Entrée : aucune) : ").strip():
        symbol = symbol.upper()
        quantity = _ask_value(f"  Quantité de {symbol} : ", _quantity)
        if quantity is not None:
            quantities[symbol] = quantity
    return cash, quantities


def _review(connection: Connection, arguments: argparse.Namespace) -> int:
    try:
        return _ask_all(connection, arguments.portfolio)
    except (EOFError, KeyboardInterrupt):
        market.write("\nInterrompu : aucune réponse n'est enregistrée.")
        return 3


def _ask_all(connection: Connection, name: str) -> int:
    service = PortfolioService(
        PostgresPortfolioStore(connection), wiring.audit_log(connection, _CLOCK), _CLOCK, _ACTOR
    )
    view = service.view(name)
    if not view.blockers:
        market.write("Portefeuille déjà contrôlé depuis le dernier mouvement : rien à faire.")
        return 0
    if Blocker.NO_MOVEMENT in view.blockers:
        market.write("Aucun mouvement : importez d'abord un fichier.")
        return 3

    if view.snapshot.issues:
        market.write(f"{len(view.snapshot.issues)} point(s) à qualifier.")
    answers = [answer for issue in view.snapshot.issues if (answer := _ask_issue(issue))]
    controls = {}
    if set(view.blockers) != {Blocker.OPEN_ISSUES}:
        for account in view.accounts:
            if values := _ask_control(view, account):
                controls[account] = values

    for reference, cost, note in answers:
        service.qualify(name, reference, cost, note)
    market.write("")
    for account, (cash, quantities) in controls.items():
        control = ControlBalance(account, _CLOCK.now(), cash, quantities)
        if found := service.record_control(name, control):
            market.write(f"Compte {account}")
            write_discrepancies(found)
        else:
            market.write(f"Compte {account} : aucun écart.")
    remaining = service.view(name).blockers
    market.write("État : " + (", ".join(remaining) or "contrôlé"))
    return 3 if remaining else 0


def add_commands(commands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    review = commands.add_parser("review", help="qualifier et contrôler, question par question")
    review.add_argument("--portfolio", required=True, help="nom du portefeuille")
    review.set_defaults(run=_review)
