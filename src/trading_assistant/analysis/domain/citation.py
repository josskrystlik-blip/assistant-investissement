"""Donnée citée par un agent, et sa comparaison avec ce que l'outil répond vraiment."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from trading_assistant.shared.canonical import JsonValue, sha256_hex
from trading_assistant.shared.data_state import DataState
from trading_assistant.shared.errors import AnalysisError

_NAMES = ("symbol", "scope", "day", "name")
_STATES = ("price_state", "state")
_DAYS = ("price_day", "day", "last_day")
_ID_LENGTH = 16


def snapshot_id(tool: str, content: JsonValue) -> str:
    """Repère d'un relevé : il change dès qu'une valeur change."""
    return sha256_hex({"tool": tool, "content": content})[:_ID_LENGTH]


@dataclass(frozen=True, slots=True)
class Citation:
    tool: str
    arguments: Mapping[str, JsonValue]
    snapshot_id: str
    path: tuple[str, ...]
    value: str | None  # `None` : l'agent signale une donnée manquante


@dataclass(frozen=True, slots=True)
class Reading:
    """Réponse d'un outil de lecture, refaite par le code au moment du dépôt."""

    tool: str
    arguments: Mapping[str, JsonValue]
    content: Mapping[str, JsonValue]
    taken_at: datetime

    @property
    def id(self) -> str:
        return snapshot_id(self.tool, self.content)


@dataclass(frozen=True, slots=True)
class DataPoint:
    citation: Citation
    status: DataState
    as_of: str | None


@dataclass(frozen=True, slots=True)
class _Found:
    value: JsonValue
    state: DataState
    as_of: str | None


def _child(node: JsonValue, key: str) -> JsonValue:
    if isinstance(node, Mapping) and key in node:
        return node[key]
    if isinstance(node, Sequence) and not isinstance(node, str):
        if key.isdecimal() and int(key) < len(node):
            return node[int(key)]
        named = [
            item
            for item in node
            if isinstance(item, Mapping) and any(item.get(name) == key for name in _NAMES)
        ]
        if len(named) == 1:
            return named[0]
    raise AnalysisError("champ introuvable ou ambigu dans le relevé")


def _same(cited: str, found: JsonValue) -> bool:
    if isinstance(found, bool):
        return cited == str(found).lower()
    try:
        return isinstance(found, int | str) and Decimal(cited) == Decimal(found)
    except ArithmeticError:
        return False


def _follow(citation: Citation, content: Mapping[str, JsonValue]) -> _Found:
    """Descend jusqu'au champ, en gardant l'état et la date les plus proches de lui."""
    node: JsonValue = content
    state = DataState.UNCERTAIN if content.get("is_complete") is False else DataState.FRESH
    as_of: str | None = None
    for key in (*citation.path, None):
        if isinstance(node, Mapping):
            states = [node[name] for name in _STATES if isinstance(node.get(name), str)]
            days = [node[name] for name in _DAYS if isinstance(node.get(name), str)]
            state = DataState(str(states[0])) if states else state
            as_of = str(days[0]) if days else as_of
        if key is not None:
            node = _child(node, key)
    return _Found(node, state, as_of)


def check(citation: Citation, reading: Reading) -> DataPoint:
    """Compare à la réponse réelle ; l'état et la date viennent d'elle, pas de l'agent."""
    if citation.snapshot_id != reading.id:
        raise AnalysisError("relevé inconnu ou périmé : relire l'outil")
    found = _follow(citation, reading.content)
    if isinstance(found.value, Mapping | list | tuple):
        raise AnalysisError("citer une seule valeur, pas un groupe")
    if found.value is None:
        if citation.value is not None:
            raise AnalysisError("cette donnée manque : ne donner aucune valeur")
        return DataPoint(citation, DataState.MISSING, None)
    if citation.value is None or not _same(citation.value, found.value):
        raise AnalysisError("la valeur ne correspond pas au relevé")
    return DataPoint(citation, found.state, found.as_of)
