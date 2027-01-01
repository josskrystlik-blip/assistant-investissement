"""Configuration externalisée. Aucun champ ne concerne un identifiant Trade Republic."""

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TA_", extra="ignore")

    db_host: str = "127.0.0.1"
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = "trading_assistant"
    db_user: str
    db_password: SecretStr | None = None
    db_password_file: Path | None = None
    eodhd_token: SecretStr | None = None
    eodhd_token_file: Path | None = None
    # Dans un conteneur, écouter partout est nécessaire : seul 127.0.0.1 publie ce port.
    console_bind: str = "127.0.0.1"
    console_port: int = Field(default=8765, ge=1024, le=65535)
    dashboard_bind: str = "127.0.0.1"
    dashboard_port: int = Field(default=8766, ge=1024, le=65535)
    dashboard_code_file: Path | None = None
    # Instrument suivi, choisi par l'utilisateur pour se comparer. Aucun par défaut.
    benchmark: str = ""

    def database_url(self) -> URL:
        password = self.db_password.get_secret_value() if self.db_password else None
        if self.db_password_file is not None:
            password = self.db_password_file.read_text(encoding="utf-8").strip()
        return URL.create(
            "postgresql+psycopg",
            username=self.db_user,
            password=password,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )

    def dashboard_code(self) -> str:
        """Code demandé à l'ouverture du tableau de bord, ou rien s'il n'est pas configuré."""
        if self.dashboard_code_file is None:
            return ""
        return self.dashboard_code_file.read_text(encoding="utf-8").strip()

    def eodhd_key(self) -> SecretStr | None:
        """Clé du fournisseur de prix, ou rien si elle n'est pas configurée."""
        if self.eodhd_token_file is not None:
            return SecretStr(self.eodhd_token_file.read_text(encoding="utf-8").strip())
        return self.eodhd_token
