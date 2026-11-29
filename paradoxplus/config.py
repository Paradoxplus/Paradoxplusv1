"""Environment configuration for the Python migration."""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    discord_token: str
    database_url: str
    owner_id: int
    data_dir: str
    host: str
    port: int
    migration_enabled: bool

    @classmethod
    def from_env(cls) -> "Settings":
        token = os.getenv("DISCORD_TOKEN", "").strip()
        if not token:
            raise RuntimeError("DISCORD_TOKEN is required")
        return cls(
            discord_token=token,
            database_url=os.getenv("DATABASE_URL", "").strip(),
            owner_id=int(os.getenv("BOT_OWNER_ID", "1367968697884606524")),
            data_dir=os.getenv("DATA_DIR", "data"),
            host="0.0.0.0",
            port=int(os.getenv("PORT", "8080")),
            migration_enabled=os.getenv("PYTHON_MIGRATION_ENABLE", "false").lower() in {"1", "true", "yes"},
        )
