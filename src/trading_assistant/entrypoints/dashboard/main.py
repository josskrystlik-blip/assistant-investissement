"""Lance le tableau de bord : `ta-dashboard`."""

import os
import sys
from pathlib import Path

from trading_assistant.shared.config import Settings

PAGE = Path(__file__).parent / "page.py"

OPTIONS = {
    "server.headless": "true",
    # Déjoue une page web qui ferait pointer son nom vers cette machine.
    "server.allowedHosts": "localhost",
    "server.enableCORS": "true",
    "server.enableXsrfProtection": "true",
    "server.maxUploadSize": "1",  # aucune page ne demande de fichier
    "server.fileWatcherType": "none",
    "server.showEmailPrompt": "false",
    "browser.gatherUsageStats": "false",
    "browser.serverAddress": "localhost",
    "client.showErrorDetails": "none",
    "client.showErrorLinks": "false",
    "client.toolbarMode": "minimal",
    "theme.light.backgroundColor": "#f4f6f5",
    "theme.light.secondaryBackgroundColor": "#ffffff",
    "theme.light.textColor": "#17211d",
    "theme.light.primaryColor": "#0b5f4a",
    "theme.light.borderColor": "#d3dbd7",
    "theme.dark.backgroundColor": "#121715",
    "theme.dark.secondaryBackgroundColor": "#1b2220",
    "theme.dark.textColor": "#e7eeea",
    "theme.dark.primaryColor": "#6fd3b4",
    "theme.dark.borderColor": "#35413c",
}


def command(settings: Settings) -> list[str]:
    options = OPTIONS | {
        "server.address": settings.dashboard_bind,
        "server.port": str(settings.dashboard_port),
    }
    flags = [f"--{name}={value}" for name, value in options.items()]
    return [sys.executable, "-m", "streamlit", "run", str(PAGE), *flags]


def main() -> None:
    words = command(Settings())
    os.execv(words[0], words)  # noqa: S606  # commande fixe, sans interpréteur de ligne
