"""Lance la console : `ta-console`."""

import uvicorn
from sqlalchemy import create_engine

from trading_assistant.entrypoints.console.app import create_app
from trading_assistant.shared.clock import SystemClock
from trading_assistant.shared.config import Settings
from trading_assistant.shared.logging import configure_logging


def main() -> None:
    configure_logging()
    settings = Settings()
    engine = create_engine(settings.database_url(), hide_parameters=True, pool_pre_ping=True)
    app = create_app(engine, SystemClock(), settings.console_port)
    # Un seul processus : les sessions vivent dans sa mémoire.
    uvicorn.run(
        app,
        host=settings.console_bind,
        port=settings.console_port,
        access_log=False,
        server_header=False,
        proxy_headers=False,
        ws="none",
    )
