"""`trading-read-mcp` : lecture seule, en pourcentages, avec le compte `ta_read`."""

import functools
import inspect
from collections.abc import Callable

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from sqlalchemy import Engine

from trading_assistant.entrypoints.mcp.readings import READING_TOOLS, Readings, stamped
from trading_assistant.entrypoints.mcp.server import NOTICE, Answer, Database, StrictServer, serve
from trading_assistant.shared.clock import Clock
from trading_assistant.shared.config import Settings

_READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)


def build(engine: Engine, clock: Clock, _settings: Settings) -> MCPServer:
    server = StrictServer(
        "trading-read-mcp",
        instructions="Lecture seule du portefeuille, des cours et des actualités. " + NOTICE,
        log_level=None,
    )
    database = Database(engine, "ta_read", read_only=True)

    def expose(name: str) -> None:
        method: Callable[..., Answer] = getattr(Readings, name)

        @functools.wraps(method)
        def call(**arguments: object) -> Answer:
            with database.session() as connection:
                return stamped(name, method(Readings(connection, clock), **arguments))

        # Le serveur publie les paramètres de la méthode, sans `self`.
        signature = inspect.signature(method)
        _self, *parameters = signature.parameters.values()
        call.__signature__ = signature.replace(parameters=parameters)  # type: ignore[attr-defined]
        server.tool(annotations=_READ)(call)

    for name in READING_TOOLS:
        expose(name)
    return server


def main() -> None:
    serve(build)
