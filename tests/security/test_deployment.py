"""SEC-050 : ce que chaque conteneur peut faire, comparé à une liste écrite à la main."""

import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).parents[2]
COMPOSE: dict[str, Any] = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
SERVICES: dict[str, dict[str, Any]] = COMPOSE["services"]

# Secrets remis à chaque service. Toute ligne nouvelle est un droit de plus : à justifier.
SECRETS = {
    "db": {"postgres", "ta_admin", "ta_read", "ta_propose", "ta_approve", "ta_worker"},
    "migrate": {"ta_admin"},
    "keys": {"ta_admin"},
    "backup": {"ta_admin", "backup_passphrase"},
    "audit-verify": {"ta_approve"},
    "portfolio": {"ta_approve"},
    "console": {"ta_approve"},
    "import": {"ta_worker"},
    "prices": {"ta_worker", "eodhd_token"},
    "decision": {"ta_propose"},
    "approval-mcp": {"ta_propose"},
    "read-mcp": {"ta_read"},
    "dashboard": {"ta_read", "dashboard_code"},
}
NETWORKS = {
    "prices": {"internal", "outbound"},
    "console": {"internal", "console"},
    "dashboard": {"internal", "dashboard"},
}


def test_each_service_only_gets_its_own_secrets() -> None:
    assert {name: set(service["secrets"]) for name, service in SERVICES.items()} == SECRETS


def test_each_service_uses_the_account_of_its_secret() -> None:
    for name, service in SERVICES.items():
        user = service["environment"].get("TA_DB_USER") if "environment" in service else None
        assert name in {"db", "backup"} or user in SECRETS[name]


def test_only_the_price_service_reaches_the_internet() -> None:
    for name, service in SERVICES.items():
        assert set(service["networks"]) == NETWORKS.get(name, {"internal"}), name
    networks = COMPOSE["networks"]
    assert networks["internal"]["internal"] is True
    masquerade = "com.docker.network.bridge.enable_ip_masquerade"
    for name in ("console", "dashboard"):
        assert networks[name]["driver_opts"][masquerade] == "false"


def test_ports_are_published_on_this_machine_only() -> None:
    ports = {name: service["ports"] for name, service in SERVICES.items() if "ports" in service}
    assert ports == {"console": ["127.0.0.1:8765:8765"], "dashboard": ["127.0.0.1:8766:8766"]}


def test_containers_cannot_write_nor_gain_rights() -> None:
    for name, service in SERVICES.items():
        assert service["security_opt"] == ["no-new-privileges:true"]
        assert "privileged" not in service
        for volume in service.get("volumes", []):
            assert volume.endswith(":ro") or volume.startswith("db-data:"), name
            assert "docker.sock" not in volume
        if name != "db":
            assert service["read_only"] is True
            assert service["cap_drop"] == ["ALL"]
            assert service["profiles"] == ["tools"]


def test_every_image_is_pinned_by_digest() -> None:
    for file in ("compose.yaml", "Dockerfile", ".github/workflows/ci.yml"):
        content = (ROOT / file).read_text(encoding="utf-8")
        for image in re.findall(r"(?:image:|^FROM) (\S+)", content, re.MULTILINE):
            local = image.startswith("trading-assistant") or image == "app"
            assert local or re.search(r"@sha256:[0-9a-f]{64}$", image), (file, image)
    for workflow in (ROOT / ".github/workflows").glob("*.yml"):
        for action in re.findall(r"uses: (\S+)", workflow.read_text(encoding="utf-8")):
            assert re.search(r"@[0-9a-f]{40}$", action), (workflow.name, action)


def test_the_image_only_receives_code() -> None:
    """Un secret ou un export posé dans le dossier n'entre pas dans une image."""
    allowed = {"src", "migrations", "pyproject.toml", "uv.lock", "README.md", "alembic.ini"}
    first, *rest = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    assert first == "*"
    assert {line.removeprefix("!") for line in rest if line.startswith("!")} == allowed


def test_git_ignores_secrets_exports_and_backups() -> None:
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert {"deploy/secrets/*", "*.csv", ".env", "*.gpg", "*.repere"} <= set(lines)
